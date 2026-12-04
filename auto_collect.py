"""Conservative automatic KOSIS e-region data acquisition. No guessing or interpolation."""
import json, math, os, re, urllib.parse, urllib.request, unicodedata, html
from collections import defaultdict, Counter
from urllib.error import HTTPError, URLError
from xml.etree import ElementTree
from pathlib import Path
from decimal import Decimal, InvalidOperation
from datetime import datetime, timezone
ROOT=Path(__file__).resolve().parent
CATALOG=json.loads((ROOT/'indicator-catalog.json').read_text(encoding='utf-8'))
FIXED_IDS={'household_income','cpi_index','heritage','library'}
REGIONS='서울 부산 대구 인천 광주 대전 울산 세종 경기 강원 충북 충남 전북 전남 경북 경남 제주'.split()
LONG='서울특별시 부산광역시 대구광역시 인천광역시 광주광역시 대전광역시 울산광역시 세종특별자치시 경기도 강원특별자치도 충청북도 충청남도 전북특별자치도 전라남도 경상북도 경상남도 제주특별자치도'.split()
def clean_label(s):
 s=unicodedata.normalize('NFKC', html.unescape(html.unescape(str(s or ''))))
 # Display-only format controls and whitespace within HTML break tags.
 s=''.join(c for c in s if unicodedata.category(c)!='Cf')
 return re.sub(r'<\s*br\s*/?\s*>',' ',s,flags=re.I).strip()
def norm(s):return re.sub(r'\s+','',unicodedata.normalize('NFKC',clean_label(s))).lower()
def item_norm(s):
 # Strip only trailing formula annotations, not demographic/industry qualifiers.
 v=norm(s)
 return re.sub(r'\([a-z](?:[/÷*×+−-][a-z0-9]+)+\)$','',v)

REGMAP={norm(x):x for x in ['전국']+REGIONS};REGMAP.update({norm(x):y for x,y in zip(LONG,REGIONS)});REGMAP.update({'강원도':'강원','전라북도':'전북','제주도':'제주'})
TOTAL={norm(s) for s in ['계','합계','전체','총계','전산업','전체업종','총지수','남녀계','남녀전체','전체(계)','전체인구','총인구','전체학교','계(전체)']}
UNIT_EQ=[{'%','퍼센트','백분율'},{'개','개소','곳'},{'명','인'},{'℃','°c','도'},{'㎡','m2','제곱미터'},{'천명','1,000명'},{'천달러','천불','1,000달러','천usd'},{'세','살'}]
def same_unit(a,b):
 a,b=norm(a),norm(b);return bool(a and b and (a==b or any(a in {norm(x) for x in g} and b in {norm(x) for x in g} for g in UNIT_EQ)))
def number(v):
 try:
  n=Decimal(str(v).replace(',','').strip());return float(n) if n.is_finite() and math.isfinite(float(n)) else None
 except (ValueError,InvalidOperation,OverflowError):return None

class APIError(Exception):
 def __init__(self,code,message):
  self.code=str(code); super().__init__(f'{code}: {message}')

def safe_text(value,key):
 s=str(value or '')
 for token in (key,urllib.parse.quote(key,safe=''),urllib.parse.quote_plus(key)):
  if token:s=s.replace(token,'[인증키 숨김]')
 s=re.sub(r'(?i)(apiKey=)[^&\s]+',r'\1[숨김]',s)
 return s[:700]

def decode_rows(raw,key):
 try:data=json.loads(raw.decode('utf-8-sig'))
 except (ValueError,UnicodeError):
  try:
   root=ElementTree.fromstring(raw)
   code=next((e.text for e in root.iter() if e.tag.split('}')[-1] in ('err','errCode')),None)
   msg=next((e.text for e in root.iter() if e.tag.split('}')[-1]=='errMsg'),'XML 오류 응답')
   if code:raise APIError(safe_text(code,key),safe_text(msg,key))
  except ElementTree.ParseError:pass
  raise APIError('FORMAT','JSON 대신 HTML/XML 또는 기타 응답 수신')
 for item in ([data] if isinstance(data,dict) else data if isinstance(data,list) else []):
  if isinstance(item,dict) and ('err' in item or 'errCode' in item):
   raise APIError(safe_text(item.get('err',item.get('errCode')),key),safe_text(item.get('errMsg','API 오류'),key))
 if not isinstance(data,list):raise APIError('FORMAT','통계자료 배열이 아닌 응답')
 if len(data)>30000:raise APIError('LIMIT','조회량 초과')
 return data

def request_rows(key,table,depth):
 q=dict(method='getList',apiKey=key,format='json',jsonVD='Y',orgId='101',tblId=table,itmId='ALL',prdSe='Y',startPrdDe='2025',endPrdDe='2025')
 q.update({f'objL{i}':'ALL' if i<=depth else '' for i in range(1,9)})
 req=urllib.request.Request('https://kosis.kr/openapi/Param/statisticsParameterData.do?'+urllib.parse.urlencode(q),headers={'User-Agent':'DATA-QUEST/8.8','Accept':'application/json'})
 try:
  with urllib.request.urlopen(req,timeout=8) as res:raw=res.read(12_000_001)
 except HTTPError as e:raise APIError('HTTP '+str(e.code),'KOSIS HTTP 오류') from None
 except URLError as e:raise APIError('NETWORK',safe_text(e.reason,key)) from None
 if len(raw)>12_000_000:raise APIError('LIMIT','응답량 초과')
 return decode_rows(raw,key)

def summarize_rows(rows):
 valid=[r for r in rows if isinstance(r,dict)]
 years=sorted({str(r.get('PRD_DE','')) for r in valid})[:4]
 periods=sorted({str(r.get('PRD_SE','(누락)')) for r in valid})[:6]
 tables=sorted({str(r.get('TBL_ID','(누락)')) for r in valid})[:4]
 regs={REGMAP[norm(r.get(f'C{i}_NM'))] for r in valid for i in range(1,9) if norm(r.get(f'C{i}_NM')) in REGMAP}
 items=sorted({str(r.get('ITM_NM','')) for r in valid})[:5]
 units=sorted({str(r.get('UNIT_NM','')) for r in valid})[:5]
 return f'응답 {len(rows)}행 / 인식 시도 {len(regs-set(["전국"]))}/17 / 시점 {", ".join(years)} / 응답 주기코드 {", ".join(periods)} / 통계표 {", ".join(tables)} / 항목 {", ".join(items)} / 단위 {", ".join(units)}'

def extract(rows,d,diagnostic=None):
 rejected=Counter(); item_examples=set(); groups=defaultdict(lambda:defaultdict(list)); aliases={norm(x) for x in d['aliases']}; required=[{norm(x) for x in s.split('|')} for s in d.get('required',[])]; allowed=set().union(*required) if required else set()
 for row in rows:
  # Request prdSe=Y; KOSIS annual response uses PRD_SE=A (some feeds Y).
  if not isinstance(row,dict):rejected['응답 형식']+=1;continue
  if str(row.get('PRD_DE','')).strip()!='2025':rejected['시점 불일치']+=1;continue
  if str(row.get('PRD_SE','')).strip().upper() not in ('A','Y'):rejected['연간 주기 불일치']+=1;continue
  if row.get('TBL_ID') and row['TBL_ID']!=d['table']:rejected['통계표ID']+=1;continue
  if row.get('ORG_ID') and str(row['ORG_ID'])!='101':rejected['기관ID']+=1;continue
  u=norm(row.get('UNIT_NM')); raw_item=item_norm(row.get('ITM_NM'))
  # Accept embedded count unit only for an explicitly labelled library count.
  embedded_library=(d['id']=='library' and raw_item in ('도서관수(관)','공공도서관수(관)') and not u)
  if d['id']=='library' and raw_item in ('도서관수(관)','공공도서관수(관)'):raw_item=raw_item[:-3]
  # Some tables include the unit in the item label rather than UNIT_NM.
  embedded_heritage=(d['id']=='heritage' and raw_item.endswith('(건)') and raw_item[:-3] in aliases and not u)
  if embedded_heritage:raw_item=raw_item[:-3]
  # Index units may be rendered with a decimal base; never accept an inflation percentage.
  index_unit=(d['id']=='cpi_index' and bool(re.fullmatch(r'(?:\()?2020(?:년)?[=.＝]100(?:\.0+)?(?:\))?',u)))
  if d['id']=='cpi_index' and raw_item in ('소비자물가지수(2020=100)','소비자물가지수(2020=100.0)'):raw_item='소비자물가지수'
  if d['id'] in FIXED_IDS and len(item_examples)<8:
   item_examples.add(str(row.get('ITM_NM',''))[:80]+' / '+str(row.get('UNIT_NM',''))[:40]+' / '+','.join(str(row.get(f'C{i}_NM',''))[:40] for i in range(1,5) if row.get(f'C{i}_NM')))
  # Equivalent labels only; no unit conversions or scaling.
  specific={'marriagerate':['인구천명당건','인구1천명당건','인구천명당','‰'],'divorcerate':['인구천명당건','인구1천명당건','인구천명당','‰'],'fertility':['가임여성1명당명','가임여자1명당명','여성1명당명','여자1명당명'],'fire':['인구만명당건','인구1만명당건','주민만명당건'],'beds':['인구천명당개','인구천명당병상','병상'],'doctors':['인구천명당명'],'publicstaff':['인구천명당명'],'cars':['1인당대'],'culture':['인구십만명당개','인구10만명당개'],'sports':['인구십만명당개','인구10만명당개'],'welfare':['인구십만명당개','인구10만명당개'],'elderlyfacility':['노인천명당개'],'schools':['교'],'kindergarten':['원'],'temp':['섭씨도'],'startups':['개사','기업']}
  # KOSIS inherited table may return a table-level compound unit. Accept only
  # the explicitly labelled fertility unit, and never age-specific fertility.
  compound_fertility=(d['id']=='fertility' and raw_item=='합계출산율' and bool(re.fullmatch(r'\(합계출산율\)가임(?:여자|여성)1명당명[,;·]?\(연령별출산율\)해당연령(?:여자|여성)인구1(?:,)?천명당명',u)))
  if not same_unit(row.get('UNIT_NM'),d['unit']) and u not in {norm(x) for x in specific.get(d['id'],[])} and not compound_fertility and not (embedded_library or embedded_heritage or index_unit or (d['id']=='library' and u in {'관','개','개소'})):rejected['단위']+=1;continue
  if d['id']=='fertility' and raw_item!='합계출산율':rejected['항목']+=1;continue
  if d['id']=='single' and raw_item!='1인가구비율':
   rejected['항목']+=1
   if len(item_examples)<3: item_examples.add(ascii(str(row.get('ITM_NM','')))[:160]+' → '+repr(raw_item)[:100])
   continue
  axes=[(n,REGMAP[norm(row.get(f'C{n}_NM'))]) for n in range(1,9) if norm(row.get(f'C{n}_NM')) in REGMAP]
  if len(axes)!=1:rejected['시도 분류']+=1;continue
  axis,reg=axes[0];code=str(row.get(f'C{axis}','')).strip()
  if not code:rejected['지역코드']+=1;continue
  dims=tuple((n,str(row.get(f'C{n}','')),norm(row.get(f'C{n}_NM'))) for n in range(1,9) if n!=axis and (row.get(f'C{n}') or row.get(f'C{n}_NM')))
  item=raw_item; names={item}|{x[2] for x in dims};
  if d['id']=='cpi_index':
   # Generic index item needs an explicit total CPI series, not a commodity subgroup.
   if item=='지수' and not names & {'총지수','소비자물가지수','소비자물가지수(총지수)'}:rejected['총지수 확인']+=1;continue
   if item not in aliases:rejected['항목']+=1;continue
  if d['id']=='household_income':
   # Actual e-region response: item 전가구 평균, separate 경상소득(전년도) axis.
   if item!='전가구평균' or not any(x[2]=='경상소득(전년도)' for x in dims):rejected['전가구 평균 경상소득 확인']+=1;continue
  if d['id']=='heritage':
   # Only the explicit sum A+B+C+D; never a component or unrelated total.
   if item!='지정등록유산':rejected['지정등록유산 합계 확인']+=1;continue
  if d['id']=='library' and item not in {'도서관수','공공도서관수'}:rejected['도서관수 항목']+=1;continue
  if not all(names & options for options in required):rejected['필수분류']+=1;continue
  # Never accept a demographic/industry subgroup unless explicitly required. Generic item only on a matching table title.
  if any(x[2] not in TOTAL|allowed|aliases for x in dims):rejected['하위분류']+=1;continue
  title=norm(row.get('TBL_NM')); expected=norm(d['name'].split('(')[0]);title_ok=bool(expected and expected in title)
  if item not in aliases|allowed and not (item in TOTAL and title_ok):rejected['항목']+=1;continue
  itemid=str(row.get('ITM_ID','')).strip()
  if not itemid:rejected['항목코드']+=1;continue
  k=(axis,itemid,item,norm(row.get('UNIT_NM')),dims)
  groups[k][reg].append((code,number(row.get('DT'))))
 out=[]
 for k,vals in groups.items():
  # exactly one regional code and one numeric value per province; even equal-value duplicates are rejected.
  if any(len(vals.get(r,[]))!=1 or vals[r][0][1] is None for r in REGIONS):rejected['계열 지역누락/중복/결측']+=1;continue
  if len({vals[r][0][0] for r in REGIONS})!=17:rejected['계열 지역코드중복']+=1;continue
  vs=[vals[r][0][1] for r in REGIONS];digits=d['digits'];margin=d['margin']
  if d['unit']=='%' and d['id'] not in ('cpi','manufacturing','services') and any(not 0<=v<=100 for v in vs):continue
  if d['id'] not in ('temp','cpi','manufacturing','services','empchange') and any(v<0 for v in vs):continue
  if any(not any(abs(v-w)+1e-9>=margin and round(v,digits)!=round(w,digits) for w in vs) for v in vs):continue
  n=vals.get('전국',[]);national=n[0][1] if len(n)==1 and n[0][0] not in {vals[r][0][0] for r in REGIONS} else None
  item_label=next((clean_label(row.get('ITM_NM')) for row in rows if isinstance(row,dict) and str(row.get('ITM_ID',''))==k[1]),k[2]);dim_labels=[x[2] for x in k[4]];description=' / '.join([item_label]+dim_labels)
  out.append(dict(id=d['id'],name=d['name'],category=d['category'],year=2025,unit=d['unit'],digits=digits,margin=margin,values=vs,national=national,source=f"KOSIS e-지방지표 · {d['table']} · {description} (2025년)",url=d['url'],tip=f"전국 상황판에서 {d['name'].split('(')[0]}을 검색하고 2025년(연간), {description} 항목을 확인하세요.",verified=True,table=d['table'],api_item=k[1],api_dimensions=k[4],api_region_codes={r:vals[r][0][0] for r in REGIONS},api_unit=k[3],collected_at=datetime.now(timezone.utc).isoformat(),**{'def':d['definition']}))
 if d['id']=='household_income':
  for v in out:
   v['tip']='전국 상황판에서 가구소득을 검색하고 2025년 조사자료의 전가구 평균 · 경상소득(전년도)을 확인하세요. 실제 소득은 2024년 기준입니다.'
   v['source']+=' · 소득 귀속연도 2024년'
 if diagnostic is not None:
  diagnostic.update(rejected)
  diagnostic['비교 계열']=len(groups)
  diagnostic['채택 계열']=len(out)
  if item_examples and not out:diagnostic['항목·단위·분류 예시']='; '.join(sorted(item_examples)) if d['id'] in FIXED_IDS else '; '.join(sorted(item_examples))
  if item_examples and not out and d['id']=='single':diagnostic['항목 원문/정규화 예시']='; '.join(sorted(item_examples))
 return out

def collect(d,key):
 if not key:return {'id':d['id'],'status':'failed','reason':'서버에 KOSIS_API_KEY 미설정'}
 reasons=[]
 for depth in (1,2,3):
  try:
   rows=request_rows(key,d['table'],depth);diagnostic={};found=extract(rows,d,diagnostic)
   if len(found)==1:
    again=extract(request_rows(key,d['table'],depth),d)
    fields=('values','national','api_item','api_dimensions','api_region_codes','api_unit')
    if len(again)==1 and all(found[0][f]==again[0][f] for f in fields):return {'id':d['id'],'status':'ok','data':found[0]}
    return {'id':d['id'],'status':'failed','reason':'재조회 값 또는 항목 불일치'}
   if len(found)>1:return {'id':d['id'],'status':'failed','reason':'조건과 일치하는 계열이 여러 개 — 자동 선택 금지 / '+summarize_rows(rows)}
   reasons.append(f'{depth}축: 검증 탈락 '+', '.join(f'{k} {v}' for k,v in diagnostic.items())+' / '+summarize_rows(rows))
  except APIError as e:
   reasons.append(f'{depth}축: '+str(e))
   if e.code in ('10','11','12','13','HTTP 401','HTTP 403','HTTP 429','NETWORK'):break
   if e.code=='21' and depth>1:break
  except Exception as e:reasons.append(f'{depth}축: '+type(e).__name__)
 return {'id':d['id'],'status':'failed','reason':safe_text(' | '.join(reasons),key) if len(' | '.join(reasons))<=700 else ' | '.join(safe_text(x,key) for x in reasons)}
