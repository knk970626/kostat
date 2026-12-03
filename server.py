import os, json, sqlite3, secrets, time, random, re, hmac, hashlib, csv, io
from pathlib import Path
from datetime import datetime, timezone
from contextlib import contextmanager
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import FileResponse, JSONResponse, Response
from urllib.parse import urlsplit
import qrcode

ROOT=Path(__file__).resolve().parent
DB=Path(os.environ.get('QUEST_DB', str(ROOT/'data'/'event.sqlite3')))
DB.parent.mkdir(parents=True, exist_ok=True)
REGIONS='서울 부산 대구 인천 광주 대전 울산 세종 경기 강원 충북 충남 전북 전남 경북 경남 제주'.split()
DATA=json.loads((ROOT/'indicators.json').read_text())
BYID={d['id']:d for d in DATA}
COLORS=['#17396d','#285ac0','#327eb3','#45679b','#34458c','#2165a1','#1b536e','#526c9d']
NAMES=['듀얼양손손난로','크리스마스꾸러미','쿤달샴푸','보조배터리']
HOLD=600
SECURE=os.getenv('QUEST_HTTPS','0')=='1'
ADMIN_PASSWORD=os.environ.get('QUEST_ADMIN_PASSWORD','')
if len(ADMIN_PASSWORD)<8: raise RuntimeError('QUEST_ADMIN_PASSWORD 환경변수에 8자 이상 관리자 비밀번호를 설정하세요.')
ADMIN_TOKEN=secrets.token_urlsafe(32) # restart invalidates administrator login only
rng=random.SystemRandom()
app=FastAPI(docs_url=None,redoc_url=None,openapi_url=None)
def defaults(): return [{'id':f'p{i+1}','name':n,'color':COLORS[i],'qty':20} for i,n in enumerate(NAMES)]
def initial(): return {'prizes':defaults(),'players':{},'claims':[], 'rev':0,'epoch':secrets.token_hex(8),'mode':'closed'}
def fresh(): return {'stage':0,'region':'','missions':[],'index':0,'visited':False,'result':None,'draw':None,'ended':False}
with sqlite3.connect(DB,timeout=30) as c:
    c.execute('PRAGMA journal_mode=WAL')
    c.execute('CREATE TABLE IF NOT EXISTS state (id INTEGER PRIMARY KEY CHECK(id=1), payload TEXT NOT NULL)')
    c.execute('INSERT OR IGNORE INTO state VALUES (1,?)',(json.dumps(initial(),ensure_ascii=False),))
@contextmanager
def tx():
    c=sqlite3.connect(DB,timeout=30,isolation_level=None)
    try:
        c.execute('BEGIN IMMEDIATE'); d=json.loads(c.execute('SELECT payload FROM state WHERE id=1').fetchone()[0]); before=json.dumps(d,ensure_ascii=False); d.setdefault('mode','open')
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
def pub(p):return {k:p[k] for k in ('id','name','color')}
def admin(r):
    if not hmac.compare_digest(r.cookies.get('quest_admin',''),ADMIN_TOKEN):raise HTTPException(401,'관리자 로그인이 필요합니다.')
def fail(msg,status=409):raise HTTPException(status,msg)
def choose(region):
    out=[]
    for i,d in enumerate(rng.sample(DATA,3)):
        v=d['values'][REGIONS.index(region)]
        pool=[r for j,r in enumerate(REGIONS) if r!=region and abs(v-d['values'][j])+1e-9>=d['margin']]
        other='전국' if i==0 and abs(v-d['national'])+1e-9>=d['margin'] else rng.choice(pool)
        out.append({'id':d['id'],'other':other,'order':rng.sample(['left','right'],2)})
    return out
def current(p):
    m=p['missions'][p['index']]; d=BYID[m['id']]; v=d['values'][REGIONS.index(p['region'])]; w=d['national'] if m['other']=='전국' else d['values'][REGIONS.index(m['other'])]
    return m,d,v,w

def view(d,p):
    s={k:p[k] for k in ('stage','region','index','visited','result','ended')};s['items']=[pub(x) for x in avail(d)];s['expired']=p.get('expired',False)
    s['sold_out']=not any(x['qty']>0 for x in d['prizes'])
    s['draw']=p['draw'].copy() if p['draw'] else None;s['mode']=d['mode']
    if s['draw'] and s['draw'].get('claimed'):
        c=next((c for c in d['claims'] if c['receipt']==s['draw'].get('receipt')),None)
        if c:s['draw'].update(claimed_at=c['at'],delivered=bool(c['delivered']))
    if p['stage']==1:
        m,di,v,w=current(p); s['mission']={**m,**{k:di[k] for k in ('name','category','tip','url','source','unit','digits','def')}}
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
                if d['mode']!='open':fail('현재 이벤트 참여가 중지되었습니다.')
                if not any(x['qty']>0 for x in d['prizes']):fail('경품이 모두 소진되었습니다.')
                region=b.get('region');
                if region not in REGIONS:fail('지역을 선택해 주세요.',400)
                p.update(stage=1,region=region,missions=choose(region))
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
                    correct='left' if v>w else 'right'
                    if b.get('choice')==correct:p['result']={'correct':correct,'v':v,'compare':w};feedback='correct'
                    else:feedback='wrong'
                else:feedback='correct'
            else:
                if p['result'] is None:fail('정답을 먼저 확인해 주세요.')
                if p['index']==2:p['stage']=2
                else:p['index']+=1
                p['visited']=False;p['result']=None
        elif a=='spin':
            if p['stage']!=2 or p['ended']:fail('미션을 먼저 완료해 주세요.')
            if not p['draw']:
                if d['mode']!='open':fail('현재 경품 추첨이 중지되었습니다.')
                items=avail(d)
                if not items:fail('현재 추첨 가능한 경품이 없습니다. 잠시 후 다시 확인해 주세요.')
                i=rng.randrange(len(items)); winner=items[i]; angle=1800+(360-(i+.5)*360/len(items))%360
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
    return {'mode':d['mode'],'rev':d['rev'],'prizes':[{**p,'held':held(d,p['id'])} for p in d['prizes']],'claims':d['claims'],'participants':sum(p['stage']>0 for p in d['players'].values())}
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
            if d['mode']!=mode:d['mode']=mode;d['rev']+=1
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
        elif a=='reset':
            if b.get('confirm')!='초기화':fail('초기화 확인 필요',400)
            if any(held(d,p['id']) for p in d['prizes']):fail('예약된 경품이 있어 초기화할 수 없습니다.')
            if any(not c['delivered'] and not c.get('cancelled') for c in d['claims']):fail('미지급 수령 내역을 먼저 처리해 주세요.')
            new=initial();new['rev']=d['rev']+1;d.clear();d.update(new)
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
