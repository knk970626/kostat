import os, json, sqlite3, secrets, time, random, re, hmac, hashlib, csv, io, math
from collections import Counter
from pathlib import Path
from datetime import datetime, timezone
from contextlib import contextmanager
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import FileResponse, JSONResponse, Response
from urllib.parse import urlsplit
import qrcode
import auto_collect as ac
import threading

ROOT=Path(__file__).resolve().parent
DB=Path(os.environ.get('QUEST_DB', str(ROOT/'data'/'event.sqlite3')))
DB.parent.mkdir(parents=True, exist_ok=True)
REGIONS='서울 부산 대구 인천 광주 대전 울산 세종 경기 강원 충북 충남 전북 전남 경북 경남 제주'.split()
DATA=json.loads((ROOT/'indicators.json').read_text())
CATEGORIES=['인구','가족','건강','교육','소득과 소비','고용과 노동','주거와 교통','문화와 여가','성장과 안정','안전','환경','사회통합']
ALLOW_DEMO=os.getenv('QUEST_ALLOW_DEMO','0')=='1'
BYID={d['id']:d for d in DATA}
def eligible(d,region):
    v=d['values'][REGIONS.index(region)]
    return [r for j,r in enumerate(REGIONS) if r!=region and abs(v-d['values'][j])+1e-9>=d['margin'] and round(v,d['digits'])!=round(d['values'][j],d['digits'])]
def validated(d):
    return (d.get('year')==2025 and d.get('verified') is True and d.get('category') in CATEGORIES and len(d.get('values',[]))==17 and all(type(v) in (float,int) and math.isfinite(v) for v in d['values']) and all(eligible(d,r) for r in REGIONS))
def bank_eligible(data):
    return (3<=len(data)<=24 and len({d['id'] for d in data})==len(data) and all(validated(d) for d in data))
def set_bank(data):
    global BYID,APPROVED,COUNTS,BANK_READY,POOL,CAN_OPEN,BANK_HASH
    BYID={d['id']:d for d in data}; APPROVED=[d for d in data if validated(d)]
    COUNTS=Counter(d['category'] for d in APPROVED)
    BANK_READY=bank_eligible(data)
    POOL=APPROVED if BANK_READY else data if ALLOW_DEMO else []
    CAN_OPEN=BANK_READY or ALLOW_DEMO
    BANK_HASH=hashlib.sha256(json.dumps(data,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
set_bank(DATA)
COLLECT_LOCK=threading.Lock()
CAT_BYID={x['id']:x for x in ac.CATALOG}
OLD_COLORS=['#17396d','#285ac0','#327eb3','#45679b','#34458c','#2165a1','#1b536e','#526c9d']
COLORS=['#F4A49C','#F7D36E','#B9D879','#9FC9EB','#D7B9EB','#F3BF99','#A8DBCE','#E3D6AC']
NAMES=['듀얼양손손난로','크리스마스꾸러미','여행용 파우치','보조배터리']
DEFAULT_QTYS=[30,44,19,20]
HOLD=600
SECURE=os.getenv('QUEST_HTTPS','0')=='1'
ADMIN_PASSWORD=os.environ.get('QUEST_ADMIN_PASSWORD','')
if len(ADMIN_PASSWORD)<8: raise RuntimeError('QUEST_ADMIN_PASSWORD 환경변수에 8자 이상 관리자 비밀번호를 설정하세요.')
ADMIN_TOKEN=secrets.token_urlsafe(32) # restart invalidates administrator login only
rng=random.SystemRandom()
app=FastAPI(docs_url=None,redoc_url=None,openapi_url=None)
def defaults(): return [{'id':f'p{i+1}','name':n,'color':COLORS[i],'qty':DEFAULT_QTYS[i]} for i,n in enumerate(NAMES)]
def initial(): return {'prizes':defaults(),'players':{},'claims':[], 'rev':0,'epoch':secrets.token_hex(8),'mode':'closed','bank_hash':BANK_HASH,'palette_v8':True,'mission_count':3}
def mission_count(d):
    n=d.get('mission_count',3)
    return n if type(n) is int and 1<=n<=3 else 3
def fresh(): return {'stage':0,'region':'','missions':[],'index':0,'visited':False,'result':None,'draw':None,'ended':False}
with sqlite3.connect(DB,timeout=30) as c:
    c.execute('PRAGMA journal_mode=WAL')
    c.execute('CREATE TABLE IF NOT EXISTS state (id INTEGER PRIMARY KEY CHECK(id=1), payload TEXT NOT NULL)')
    c.execute('INSERT OR IGNORE INTO state VALUES (1,?)',(json.dumps(initial(),ensure_ascii=False),))
@contextmanager
def tx():
    c=sqlite3.connect(DB,timeout=30,isolation_level=None)
    try:
        c.execute('BEGIN IMMEDIATE'); d=json.loads(c.execute('SELECT payload FROM state WHERE id=1').fetchone()[0]); before=json.dumps(d,ensure_ascii=False); d.setdefault('mode','open'); set_bank(d.get('active_bank', DATA))
        # preserve physical stock and claims, migrate old wheel palette and invalidate only incomplete old quizzes
        if d.get('bank_hash')!=BANK_HASH or not d.get('palette_v8'):
            cmap=dict(zip(OLD_COLORS,COLORS))
            for item in d['prizes']:item['color']=cmap.get(item['color'],item['color'])
            for player in d['players'].values():
                if player.get('draw'):
                    for item in player['draw']['items']:item['color']=cmap.get(item['color'],item['color'])
                elif player.get('stage',0)>0:player.clear();player.update(fresh())
            d['bank_hash']=BANK_HASH;d['palette_v8']=True;d['mode']='closed';d['rev']+=1
        # Remove retired candidates and only obsolete library failure; preserve other collected values.
        if d.get('catalog_revision')!='8.8':
            d['collection']={k:v for k,v in d.get('collection',{}).items() if k in CAT_BYID and (k not in {'library','household_income','heritage'} or v.get('status')=='ok')}
            d['catalog_revision']='8.8'
        # Older incomplete missions may still contain a nationwide comparison.
        if d.get('quiz_revision')!='8.9':
            for player in d['players'].values():
                if player.get('stage')==1 and any(m.get('other') not in REGIONS for m in player.get('missions',[])):
                    player.clear();player.update(fresh())
            d['quiz_revision']='8.9'
        yield d
        after=json.dumps(d,ensure_ascii=False)
        if before!=after:c.execute('UPDATE state SET payload=? WHERE id=1',(after,))
        c.commit()
    except BaseException:c.rollback();raise
    finally:c.close()
def expire(d):
    for p in d['players'].values():
        w=p.get('draw')
        if w and not w.get('claimed') and w['expires']<=time.time():p['draw']=None;p['expired']=True;d['rev']+=1
def held(d,pid): return sum(1 for p in d['players'].values() if p.get('draw') and not p['draw'].get('claimed') and p['draw']['id']==pid)
def avail(d): return [p for p in d['prizes'] if p['qty']>held(d,p['id'])]
# All available prizes remain eligible; prioritize seasonal stock by name.
# Integer tickets = unreserved stock * priority. Existing database records are untouched.
def prize_priority(p):
    name=re.sub(r'\s+', '', p['name'])
    if '크리스마스' in name:return 3
    if '손난로' in name:return 2
    return 1

def draw_options(d):
    options=[(p,p['qty']-held(d,p['id'])) for p in d['prizes']]
    return [(p,n*prize_priority(p)) for p,n in options if n>0]

def weighted_draw(options):
    ticket=rng.randrange(sum(n for _,n in options))
    for i,(item,n) in enumerate(options):
        if ticket<n:return i,item
        ticket-=n
    raise RuntimeError('Invalid prize weights')

def pub(p):return {k:p[k] for k in ('id','name','color')}
def admin(r):
    if not hmac.compare_digest(r.cookies.get('quest_admin',''),ADMIN_TOKEN):raise HTTPException(401,'관리자 로그인이 필요합니다.')
def fail(msg,status=409):raise HTTPException(status,msg)
# Wording is tied to the statistical meaning, and direction is stored in each mission.
QUESTION_FORMS={
 'fertility':('합계출산율','높','낮'), 'marriage':('평균 초혼연령(여자)','높','낮'),
 'elderly':('고령인구비율','높','낮'), 'sexratio':('남녀성비','높','낮'),
 'single':('1인가구비율','높','낮'), 'elderlyalone':('독거노인가구비율','높','낮'),
 'beds':('인구 천명당 의료기관 병상수','많','적'), 'doctors':('인구 천명당 의사수','많','적'),
 'classsize':('초등학교 학급당 학생수','많','적'), 'teacher':('초등학교 교원 1인당 학생수','많','적'),
 'schools':('초등학교 수','많','적'), 'students':('초등학교 학생수','많','적'),
 'kindergarten':('유치원 수','많','적'), 'kindkids':('유치원 원아수','많','적'),
 'household_income':('가구소득','많','적'), 'cpi_index':('소비자물가지수','높','낮'),
 'newinsured':('고용보험 신규취득자수','많','적'), 'empchange':('취업자 증감 규모','크','작'),
 'career':('경력단절여성인구','많','적'), 'cars':('1인당 자동차 등록대수','많','적'),
 'heritage':('지정등록유산 수','많','적'), 'library':('도서관 수','많','적'),
 'startups':('창업기업수','많','적'), 'exports':('수출액','많','적'), 'imports':('수입액','많','적'),
 'farms':('농가수','많','적'), 'fire':('주민 만명당 화재발생 건수','많','적'),
 'fires':('화재발생 건수','많','적'), 'childacc':('어린이 교통사고건수','많','적'),
 'oldacc':('노인 교통사고건수','많','적'), 'firestaff':('소방공무원 1인당 담당 주민수','많','적'),
 'temp':('연평균 기온','높','낮'), 'rain':('연간 강수량','많','적'),
 'welfare':('인구 십만명당 사회복지시설수','많','적'), 'elderlyfacility':('노인 천명당 노인여가복지시설수','많','적'),
 'welfarestaff':('사회복지전담 공무원 현원','많','적'), 'publicstaff':('인구 천명당 지방자치단체 공무원 현원','많','적'),
 'disability':('등록장애인수','많','적'), 'publictotal':('지방자치단체 공무원 현원','많','적'),
}
def question(d,direction):
    # Signed change compares the signed statistic, not absolute magnitude.
    if d['id']=='empchange':return '어느 지역의 취업자 증감 수치가 더 '+('높을까요?' if direction=='higher' else '낮을까요?')
    name,high,low=QUESTION_FORMS.get(d['id'],(d['name'],'높','낮'))
    last=ord(name[-1]); particle='이' if 0xAC00<=last<=0xD7A3 and (last-0xAC00)%28 else '가'
    # Parenthetical qualifier may end with punctuation: use the natural topic instead.
    if name.endswith(')'):return f'어느 지역이 {name}에서 더 '+('높은 수치를 보일까요?' if direction=='higher' else '낮은 수치를 보일까요?')
    stem=high if direction=='higher' else low
    ending={'높':'높을까요?','낮':'낮을까요?','많':'많을까요?','적':'적을까요?','크':'클까요?','작':'작을까요?'}[stem]
    return f'어느 지역의 {name}{particle} 더 {ending}'
def choose(region,count=3):
    out=[]
    groups={c:[di for di in POOL if di['category']==c and eligible(di,region)] for c in CATEGORIES}
    groups={c:ds for c,ds in groups.items() if ds}
    selected=[rng.choice(groups[c]) for c in rng.sample(list(groups),min(count,len(groups)))]
    if len(selected)<count:
        used={d['id'] for d in selected}
        rest=[d for d in POOL if d['id'] not in used and eligible(d,region)]
        if len(rest)<count-len(selected):fail('출제 자료를 확인해 주세요.')
        selected+=rng.sample(rest,count-len(selected))
    rng.shuffle(selected)
    directions=([rng.choice(['higher','lower'])] if count==1 else ['higher','lower']+[rng.choice(['higher','lower']) for _ in range(count-2)]);rng.shuffle(directions)
    for d,direction in zip(selected,directions):
        out.append({'id':d['id'],'other':rng.choice(eligible(d,region)),'order':['left','right'],'direction':direction})
    return out
def current(p):
    m=p['missions'][p['index']]; d=BYID[m['id']]; v=d['values'][REGIONS.index(p['region'])]; w=d['values'][REGIONS.index(m['other'])]
    return m,d,v,w

def view(d,p):
    s={k:p[k] for k in ('stage','region','index','visited','result','ended')};s['items']=[pub(x) for x,_ in draw_options(d)];s['expired']=p.get('expired',False)
    s['mission_count']=len(p['missions']) if p['missions'] else mission_count(d)
    s['sold_out']=not any(x['qty']>0 for x in d['prizes'])
    s['draw']=p['draw'].copy() if p['draw'] else None;s['mode']=d['mode'];s['bank_ready']=CAN_OPEN
    if s['draw'] and s['draw'].get('claimed'):
        c=next((c for c in d['claims'] if c['receipt']==s['draw'].get('receipt')),None)
        if c:s['draw'].update(claimed_at=c['at'],delivered=bool(c['delivered']))
    if p['stage']==1:
        m,di,v,w=current(p); s['mission']={**m,**{k:di[k] for k in ('name','category','tip','url','source','unit','digits','def')},'prompt':question(di,m.get('direction','higher')),'order':['left','right']}
    return s

def token(r,d):
    t=r.cookies.get('quest_player',''); return t if t in d['players'] else secrets.token_urlsafe(24)
def respond(s,t):
    resp=JSONResponse(s);resp.set_cookie('quest_player',t,httponly=True,samesite='lax',secure=SECURE,max_age=86400*7,path='/');return resp
@app.middleware('http')
async def protections(r,call_next):
    if r.method=='POST' and (not r.headers.get('content-type','').startswith('application/json') or r.headers.get('sec-fetch-site') in ('cross-site','same-site')): return JSONResponse({'detail':'허용되지 않는 요청'},status_code=403)
    response=await call_next(r);response.headers['Cache-Control']='no-store';response.headers['X-Content-Type-Options']='nosniff';response.headers['Referrer-Policy']='no-referrer';response.headers['X-Frame-Options']='DENY';return response
@app.get('/healthz')
def health():return {'ok':True}
@app.get('/admin')
def admin_home():return FileResponse(ROOT/'index.html')
@app.get('/')
def home(): return FileResponse(ROOT/'index.html')
@app.get('/app.js')
def script():return FileResponse(ROOT/'app.js',media_type='application/javascript')
@app.get('/api/state')
def state(r:Request):
    with tx() as d:
        expire(d); t=token(r,d); p=d['players'].setdefault(t,fresh());return respond(view(d,p),t)
@app.post('/api/play')
def play(r:Request,b:dict):
    with tx() as d:
        expire(d);t=r.cookies.get('quest_player','');p=d['players'].get(t)
        if p is None:fail('세션이 만료되었습니다. 화면을 새로고침해 주세요.')
        a=b.get('action'); idx=b.get('index'); feedback=None
        if a=='start':
            if p['stage']==0:
                if not CAN_OPEN:fail('정답 자료 검증 후 운영할 수 있습니다.')
                if d['mode']!='open':fail('현재 이벤트 참여가 중지되었습니다.')
                if not any(x['qty']>0 for x in d['prizes']):fail('경품이 모두 소진되었습니다.')
                region=b.get('region');
                if region not in REGIONS:fail('지역을 선택해 주세요.',400)
                p.update(stage=1,region=region,missions=choose(region,mission_count(d)))
        elif a=='restart':
            # Each completed round retains its own draw and claim history. A new
            # browser session starts only after the prior round has ended.
            if p['stage']!=0:
                if not p['ended'] or not p.get('draw') or not p['draw'].get('claimed'):
                    fail('현재 미션과 경품 수령을 먼저 완료해 주세요.')
                t=secrets.token_urlsafe(24);p=fresh();d['players'][t]=p
        elif a=='back':
            if p['stage']!=1 or p['index']!=0 or idx!=0:fail('첫 번째 미션에서만 지역을 다시 선택할 수 있습니다.')
            p.clear();p.update(fresh())
        elif a in ('visit','grade','next'):
            if p['stage']!=1 or idx!=p['index']:fail('미션 화면이 변경되었습니다. 다시 불러와 주세요.')
            if a=='visit':p['visited']=True
            elif a=='grade':
                if not p['visited']:fail('e-지방지표 방문 버튼을 먼저 눌러 주세요.')
                m,di,v,w=current(p)
                if p['result'] is None:
                    correct='left' if (v<w if m.get('direction')=='lower' else v>w) else 'right'
                    if b.get('choice')==correct:p['result']={'correct':correct,'v':v,'compare':w};feedback='correct'
                    else:feedback='wrong'
                else:feedback='correct'
            else:
                if p['result'] is None:fail('정답을 먼저 확인해 주세요.')
                if p['index']+1==len(p['missions']):p['stage']=2
                else:p['index']+=1
                p['visited']=False;p['result']=None
        elif a=='spin':
            if p['stage']!=2 or p['ended']:fail('미션을 먼저 완료해 주세요.')
            if not p['draw']:
                if d['mode']!='open':fail('현재 경품 추첨이 중지되었습니다.')
                options=draw_options(d)
                if not options:fail('현재 추첨 가능한 경품이 없습니다. 잠시 후 다시 확인해 주세요.')
                items=[x for x,_ in options]
                i,winner=weighted_draw(options); angle=1800+(360-(i+.5)*360/len(items))%360
                p['draw']={'id':winner['id'],'name':winner['name'],'items':[pub(x) for x in items],'angle':angle,'expires':time.time()+HOLD,'claimed':False};p['expired']=False;d['rev']+=1
        elif a=='claim':
            w=p['draw']
            if not w:fail('당첨 예약이 만료되었습니다. 다시 추첨해 주세요.')
            if w.get('cancelled'):fail('취소된 수령 건입니다.')
            if not w['claimed']:
                x=next((x for x in d['prizes'] if x['id']==w['id']),None)
                if not x or x['qty']<=0:fail('경품 재고를 확인해 주세요.')
                x['qty']-=1;w['claimed']=True;w['receipt']=secrets.token_hex(4).upper()
                while any(c['receipt']==w['receipt'] for c in d['claims']):w['receipt']=secrets.token_hex(4).upper()
                d['claims'].append({'receipt':w['receipt'],'id':w['id'],'name':w['name'],'at':datetime.now(timezone.utc).isoformat(),'delivered':False});d['rev']+=1
        elif a=='end':
            if not p['draw'] or not p['draw']['claimed']:fail('경품 수령을 먼저 확정해 주세요.')
            p['ended']=True
        else:fail('잘못된 요청입니다.',400)
        s=view(d,p);s['feedback']=feedback;return respond(s,t)
@app.post('/api/admin/login')
def login(r:Request,b:dict):
    # password is configured server-side; no password embedded in public JS
    pw=b.get('password','')
    if not isinstance(pw,str) or not hmac.compare_digest(pw.encode(),ADMIN_PASSWORD.encode()):
        time.sleep(0.5);fail('비밀번호를 확인해 주세요.',401)
    resp=JSONResponse({'ok':True});resp.set_cookie('quest_admin',ADMIN_TOKEN,httponly=True,samesite='strict',secure=SECURE,max_age=3600*8,path='/');return resp
@app.post('/api/admin/logout')
def logout():
    resp=JSONResponse({'ok':True});resp.delete_cookie('quest_admin',path='/');return resp
def adminview(d):
    review=collection_view(d)
    return {'data_review':{k:review[k] for k in ('key_ready','count','categories','counts','ready')},'bank_ready':CAN_OPEN,'bank_count':len(POOL),'mission_count':mission_count(d),'bank_categories':len({di['category'] for di in POOL}),'mode':d['mode'],'rev':d['rev'],'prizes':[{**p,'held':held(d,p['id'])} for p in d['prizes']],'claims':d['claims'],'participants':sum(p['stage']>0 for p in d['players'].values())}
@app.get('/api/admin/state')
def adminstate(r:Request):
    admin(r)
    with tx() as d:expire(d);return adminview(d)
@app.post('/api/admin/update')
def adminupdate(r:Request,b:dict):
    admin(r)
    with tx() as d:
        expire(d); a=b.get('action')
        if a=='mode':
            mode=b.get('mode')
            if mode not in ('open','paused','closed'):fail('잘못된 운영 상태',400)
            if mode=='open' and COLLECT_LOCK.locked():fail('통계 수집 중에는 시작할 수 없습니다.')
            if mode=='open' and not CAN_OPEN:
                review=collection_view(d)
                if not review['key_ready']:fail('통계자료 메뉴: Render에 KOSIS_API_KEY를 설정하세요.')
                if review['ready']:fail('통계자료 메뉴에서 검토 및 출제 데이터 확정을 먼저 눌러 주세요.')
                fail(f"통계자료 확보 부족: {review['count']}/3종, {review['categories']}개 분야. 일괄 수집 및 검토 확정이 필요합니다.")
            if mode=='paused' and not CAN_OPEN:fail('행사 시작 전에는 종료 상태에서 통계자료를 준비하세요.')
            if d['mode']!=mode:d['mode']=mode;d['rev']+=1
        elif a=='mission_count':
            count=b.get('count')
            if type(count) is not int or not 1<=count<=3:fail('문제 수는 1~3개 중에서 선택하세요.',400)
            if mission_count(d)!=count:d['mission_count']=count;d['rev']+=1
        elif a=='save':
            if b.get('rev')!=d['rev']:fail('다른 참여자의 추첨/수령으로 재고가 변경되었습니다. 새로고침 후 다시 수정해 주세요.')
            items=b.get('prizes');
            if not isinstance(items,list) or len(items)>8:fail('최대 8종까지 등록 가능합니다.',400)
            names=set();ids=set(); clean=[];old={p['id']:p for p in d['prizes']}
            for p in items:
                if not isinstance(p,dict):fail('잘못된 경품 설정',400)
                name=str(p.get('name','')).strip(); pid=p.get('id'); qty=p.get('qty'); color=p.get('color')
                if not name or len(name)>24 or name in names or not isinstance(pid,str) or not re.fullmatch(r'[a-zA-Z0-9-]{1,60}',pid) or pid in ids or type(qty)!=int or not 0<=qty<=9999 or color not in COLORS:fail('경품명, 수량, 중복 여부를 확인해 주세요.',400)
                n=held(d,pid)
                if qty<n or (n and (pid not in old or name!=old[pid]['name'] or color!=old[pid]['color'])):fail('예약 중인 경품의 이름·색상은 변경할 수 없으며 수량은 예약 수량 이상이어야 합니다.')
                names.add(name);ids.add(pid);clean.append({'id':pid,'name':name,'qty':qty,'color':color})
            if any(held(d,p['id']) and p['id'] not in ids for p in d['prizes']):fail('예약 중인 경품은 삭제할 수 없습니다.')
            pending={c.get('id') for c in d['claims'] if not c['delivered'] and not c.get('cancelled')}
            if any(pid not in ids or next(x for x in clean if x['id']==pid)['name']!=old[pid]['name'] for pid in pending if pid in old):fail('미지급 수령 건이 있는 경품은 삭제하거나 이름을 바꿀 수 없습니다.')
            d['prizes']=clean;d['rev']+=1
        elif a=='deliver':
            claim=next((c for c in d['claims'] if c['receipt']==b.get('receipt')),None)
            if not claim:fail('수령 내역이 없습니다.',404)
            if claim.get('cancelled'):fail('취소된 수령번호입니다.')
            if claim['delivered']:fail('이미 실물 지급이 확인된 수령번호입니다.')
            claim['delivered']=True;d['rev']+=1
        elif a=='cancel':
            claim=next((c for c in d['claims'] if c['receipt']==b.get('receipt')),None)
            if not claim:fail('수령 내역이 없습니다.',404)
            if claim['delivered'] or claim.get('cancelled'):fail('이미 지급 또는 취소된 건입니다.')
            player=next((p for p in d['players'].values() if p.get('draw') and p['draw'].get('receipt')==claim['receipt']),None)
            pid=claim.get('id') or (player['draw']['id'] if player else None)
            item=next((p for p in d['prizes'] if p['id']==pid),None)
            if not item:fail('해당 경품이 삭제되어 복구할 수 없습니다. 관리자에게 문의하세요.')
            item['qty']+=1;claim['cancelled']=True;claim['cancelled_at']=datetime.now(timezone.utc).isoformat()
            if player:player['draw']['cancelled']=True;player['ended']=True
            d['rev']+=1
        elif a=='reset_test':
            if b.get('confirm')!='모의테스트 초기화':fail('모의 테스트 초기화 확인 필요',400)
            if d['mode']!='closed':fail('행사를 종료한 후 모의 테스트를 초기화해 주세요.')
            if COLLECT_LOCK.locked():fail('통계자료 수집 중에는 초기화할 수 없습니다.')
            if b.get('rev')!=d['rev']:fail('참여·재고 상태가 변경되었습니다. 현황을 새로고침한 후 다시 시도하세요.')
            # Claims decrement stock only once. Cancelled claims have already restored it.
            # Holds never decrement stock. Keep the configured prize list and active bank.
            returned=Counter(c.get('id') for c in d['claims'] if not c.get('cancelled'))
            if any(p['qty']+returned[p['id']]>9999 for p in d['prizes']):fail('복원 수량이 9999개를 초과합니다. 경품 설정을 확인하세요.')
            for p in d['prizes']:p['qty']+=returned[p['id']]
            d['players']={};d['claims']=[];d.pop('draw_streak',None)
            d['epoch']=secrets.token_hex(8);d['rev']+=1
        elif a=='reset':
            if b.get('confirm')!='초기화':fail('초기화 확인 필요',400)
            if any(held(d,p['id']) for p in d['prizes']):fail('예약된 경품이 있어 초기화할 수 없습니다.')
            if any(not c['delivered'] and not c.get('cancelled') for c in d['claims']):fail('미지급 수령 내역을 먼저 처리해 주세요.')
            new=initial();new['mission_count']=mission_count(d);new['rev']=d['rev']+1;new['active_bank']=d.get('active_bank', DATA);new['collection']=d.get('collection',{});d.clear();d.update(new)
        else:fail('잘못된 요청입니다.',400)
        return adminview(d)
@app.get('/api/admin/export')
def export(r:Request):
    admin(r)
    with tx() as d:
        out=io.StringIO();w=csv.writer(out);w.writerow(['수령번호','경품','수령시각(UTC)','실물지급확인'])
        for c in d['claims']:
            name=c['name'];w.writerow([c['receipt'],"'"+name if name[0] in '=+-@' else name,c['at'],'취소' if c.get('cancelled') else '완료' if c['delivered'] else '미완료'])
        return Response('\ufeff'+out.getvalue(),media_type='text/csv',headers={'Content-Disposition':'attachment; filename="quest-claims.csv"'})

@app.get('/api/admin/qr')
def qr(r:Request,url:str,download:bool=False):
    admin(r)
    parsed=urlsplit(url)
    if len(url)>500 or parsed.scheme not in ('http','https') or not parsed.netloc or parsed.username or parsed.password or parsed.fragment or parsed.query:fail('올바른 참여용 웹 주소를 입력하세요.',400)
    img=qrcode.make(url);buf=io.BytesIO();img.save(buf,format='PNG')
    headers={'Content-Disposition':'attachment; filename="data-quest-qr.png"'} if download else {}
    return Response(buf.getvalue(),media_type='image/png',headers=headers)

# Acquisition runs only on explicit administrator request, one table per HTTP request.
# Results are staged separately from the active quiz bank. SQLite serializes activation and gameplay.
def collection_view(d):
    results=d.get('collection',{})
    ok=[x['data'] for x in results.values() if x['status']=='ok']
    counts=Counter(x['category'] for x in ok)
    return {'key_ready':bool(os.getenv('KOSIS_API_KEY','').strip()),'mode':d['mode'],
            'catalog':[{'id':x['id'],'name':x['name'],'category':x['category'],'table':x['table']} for x in ac.CATALOG],
            'results':results,'count':len(ok),'categories':len(counts),'counts':dict(counts),
            'fixed_missing':sorted(ac.FIXED_IDS-{x['id'] for x in ok}),
            'ready':bank_eligible(ok),
            'active_count':len(POOL),'active_ready':BANK_READY,'active_hash':BANK_HASH}
@app.get('/api/admin/data')
def data_status(r:Request):
    admin(r)
    with tx() as d:return collection_view(d)
@app.post('/api/admin/data')
def data_action(r:Request,b:dict):
    admin(r);action=b.get('action')
    if action=='collect':
        id=b.get('id');candidate=CAT_BYID.get(id)
        if not candidate:fail('알 수 없는 지표',400)
        if not COLLECT_LOCK.acquire(blocking=False):fail('다른 수집 작업이 진행 중입니다.')
        try:
            with tx() as d:
                if d['mode']!='closed':fail('행사를 종료한 상태에서만 수집할 수 있습니다.')
                if not os.getenv('KOSIS_API_KEY','').strip():fail('Render에 KOSIS_API_KEY를 설정하세요.')
                results=d.setdefault('collection',{})
                if id in results and not (b.get('retry') is True and results[id]['status']=='failed'):return collection_view(d)
                if sum(x['status']=='ok' and x['data']['category']==candidate['category'] for x in results.values())>=2:
                    results[id]={'id':id,'status':'skipped','reason':'해당 분야 2종 확보'};return collection_view(d)
            result=ac.collect(candidate,os.getenv('KOSIS_API_KEY','').strip())
            with tx() as d:
                if d['mode']!='closed':fail('운영 상태가 변경되어 저장하지 않았습니다.')
                d.setdefault('collection',{})[id]=result;return collection_view(d)
        finally:COLLECT_LOCK.release()
    if not COLLECT_LOCK.acquire(blocking=False):fail('수집 진행 중에는 확정 또는 초기화할 수 없습니다.')
    try:
        with tx() as d:
            if d['mode']!='closed':fail('행사를 종료한 상태에서만 변경할 수 있습니다.')
            if action=='clear':d['collection']={};return collection_view(d)
            if action=='retry_failed':
                d['collection']={k:v for k,v in d.get('collection',{}).items() if v['status']!='failed' or v.get('reason')=='관리자 검토 제외'};return collection_view(d)
            if action=='exclude':
                id=b.get('id');results=d.get('collection',{})
                if id not in results:fail('수집 내역 없음',404)
                results[id]={'id':id,'status':'failed','reason':'관리자 검토 제외'}
                # Previously skipped reserve candidates become eligible again.
                for k in list(results):
                    if results[k]['status']=='skipped' and CAT_BYID[k]['category']==CAT_BYID[id]['category']:del results[k]
                return collection_view(d)
            if action=='activate':
                if b.get('confirm')!='검토확정':fail('검토 확인이 필요합니다.',400)
                if not collection_view(d)['ready']:fail('검증된 서로 다른 지표 3종 이상 확보 필요')
                bank=[x['data'] for x in d['collection'].values() if x['status']=='ok']
                if not all(validated(x) for x in bank):fail('정답 데이터 검증 오류')
                d['active_bank']=bank;set_bank(bank)
                if not BANK_READY:fail('정답 데이터 검증 오류')
                d['bank_hash']=BANK_HASH;d['mode']='closed';d['rev']+=1
                for player in d['players'].values():
                    if not player.get('draw') and player.get('stage',0)>0:player.clear();player.update(fresh())
                return collection_view(d)
            fail('잘못된 요청',400)
    finally:COLLECT_LOCK.release()
@app.get('/api/admin/data/export')
def data_export(r:Request):
    admin(r)
    with tx() as d:
        out=io.StringIO();w=csv.writer(out);w.writerow(['분야','지표명','통계표ID','상태','사유','항목','단위','전국']+REGIONS)
        for item in ac.CATALOG:
            x=d.get('collection',{}).get(item['id'],{});v=x.get('data',{})
            w.writerow([item['category'],item['name'],item['table'],x.get('status','미조회'),x.get('reason',''),v.get('source',''),v.get('unit',''),v.get('national','')]+v.get('values',[]))
        return Response('\ufeff'+out.getvalue(),media_type='text/csv',headers={'Content-Disposition':'attachment; filename="quest-data-review.csv"'})

@app.get('/api/admin/data/backup')
def data_backup(r:Request):
    admin(r)
    with tx() as d:
        if not BANK_READY:fail('확정된 정식 출제 자료가 없습니다.',404)
        return Response(json.dumps(POOL,ensure_ascii=False,indent=2),media_type='application/json',headers={'Content-Disposition':'attachment; filename="indicators.json"'})
