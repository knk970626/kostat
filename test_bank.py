"""Synthetic API fixtures: no official statistics and no real key used."""
import os,tempfile,collections,json,subprocess,sys
from pathlib import Path
os.environ.update(QUEST_DB=str(Path(tempfile.mkdtemp())/'event.sqlite3'),QUEST_ADMIN_PASSWORD='test-only-password',QUEST_ALLOW_DEMO='0',QUEST_HTTPS='0',KOSIS_API_KEY='mock-not-real')
import auto_collect as ac
import server
from fastapi.testclient import TestClient

def rows(d):
    output=[]
    for i,r in enumerate(ac.REGIONS):
        row={'PRD_DE':'2025','PRD_SE':'A','TBL_ID':d['table'],'TBL_NM':d['name'],'ORG_ID':'101','C1':str(100+i),'C1_NM':r,'ITM_ID':'I','ITM_NM':d['aliases'][0],'UNIT_NM':d['unit'],'DT':str(i+1)}
        for j,req in enumerate(d.get('required',[]),2):row.update({f'C{j}':'X',f'C{j}_NM':req.split('|')[0]})
        output.append(row)
    return output
x=ac.CATALOG[0];raw=rows(x)
assert len(ac.extract(raw,x))==1
assert not ac.extract(raw[:-1],x)
assert not ac.extract(raw+[raw[0]],x)
assert not ac.extract([{**r,'PRD_DE':'2024'} for r in raw],x)
assert not ac.extract([{**r,'UNIT_NM':'bad'} for r in raw],x)
assert not ac.extract([{**r,'DT':'-'} for r in raw],x)
assert not ac.extract([{**r,'C2':'M','C2_NM':'남자'} for r in raw],x)
assert len(ac.extract(raw+[{**r,'ITM_ID':'II'} for r in raw],x))==2
ac.request_rows=lambda key,tbl,depth:rows(next(d for d in ac.CATALOG if d['table']==tbl))
assert ac.collect(x,'mock')['status']=='ok'
# same request changes values: excluded
calls=iter([raw,[{**r,'DT':str(i+2)} for i,r in enumerate(raw)]])
ac.request_rows=lambda *a:next(calls)
assert ac.collect(x,'mock')['status']=='failed'
# Admin workflow: one failed candidate per category, replacements then quota skip.
seen=collections.Counter()
def mocked(d,key):
    seen[d['category']]+=1
    if seen[d['category']]==1 and d['id'] not in ac.FIXED_IDS:return {'id':d['id'],'status':'failed','reason':'fixture simulated failure'}
    found=ac.extract(rows(d),d);assert len(found)==1,d['id']
    return {'id':d['id'],'status':'ok','data':found[0]}
ac.collect=mocked
c=TestClient(server.app);public=TestClient(server.app)
assert public.get('/api/admin/data').status_code==401
assert public.post('/api/admin/data',json={'action':'collect','id':x['id']}).status_code==401
assert c.post('/api/admin/login',json={'password':'test-only-password'}).status_code==200
status=c.get('/api/admin/state').json();assert not status['bank_ready'] and status['data_review']['count']==0 and status['data_review']['key_ready']
r=c.post('/api/admin/update',json={'action':'mode','mode':'open'});assert r.status_code==409 and '확보 부족' in r.json()['detail']
assert c.post('/api/admin/update',json={'action':'mode','mode':'paused'}).status_code==409
for d in ac.CATALOG:
    r=c.post('/api/admin/data',json={'action':'collect','id':d['id']});assert r.status_code==200,r.text
s=r.json();assert s['ready'] and s['count']==24 and s['categories']==12
assert all(n==2 for n in s['counts'].values())
assert sum(v['status']=='failed' for v in s['results'].values())==10
assert sum(v['status']=='skipped' for v in s['results'].values())==len(ac.CATALOG)-34
staged=c.get('/api/admin/state').json();assert not staged['bank_ready'] and staged['data_review']['ready']
r=c.post('/api/admin/update',json={'action':'mode','mode':'open'});assert r.status_code==409 and '출제 데이터 확정' in r.json()['detail']
assert c.post('/api/admin/data',json={'action':'activate','confirm':'검토확정'}).status_code==200
assert c.get('/api/admin/state').json()['bank_ready']==True
assert c.post('/api/admin/update',json={'action':'mode','mode':'open'}).status_code==200
assert c.post('/api/admin/data',json={'action':'clear'}).status_code==409
for region in server.REGIONS:
    for _ in range(100):
        ms=server.choose(region);assert len({server.BYID[m['id']]['category'] for m in ms})==3
        for m in ms:assert m['other'] in server.eligible(server.BYID[m['id']],region)
# Restart load from SQLite, not source demo data.
subprocess.run([sys.executable,'-c',"import server; from fastapi.testclient import TestClient; c=TestClient(server.app); s=c.get('/api/state').json(); assert s['bank_ready'] and s['mode']=='open'"],check=True,env=os.environ)
assert c.post('/api/admin/update',json={'action':'mode','mode':'closed'}).status_code==200
assert c.post('/api/admin/data',json={'action':'clear'}).status_code==200
assert c.get('/api/admin/state').json()['bank_ready']==True
assert sum(x['qty'] for x in c.get('/api/admin/state').json()['prizes'])==80
print('PASS: mock API missing/duplicate/year/unit/subgroup/ambiguous/requery rejection; 10 failed candidates replaced; 24/12 bank; 5,100 questions; authentication, staging, activation, restart persistence, stock unchanged')
