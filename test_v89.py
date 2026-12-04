"""Synthetic answer data only: regression for minimum bank, both directions, and session preservation."""
import os,tempfile,copy
from pathlib import Path
os.environ.update(QUEST_DB=str(Path(tempfile.mkdtemp())/'event.sqlite3'),QUEST_ADMIN_PASSWORD='test-only-password',QUEST_ALLOW_DEMO='0',QUEST_HTTPS='0',KOSIS_API_KEY='mock')
from fastapi.testclient import TestClient
import server
D={x['id']:x for x in server.ac.CATALOG}
def data(id):
 d=D[id]
 return dict(id=id,name=d['name'],category=d['category'],year=2025,verified=True,values=[10*(i+1) for i in range(17)],margin=d['margin'],digits=d['digits'],unit=d['unit'],national=999,url=d['url'],source='synthetic test',tip='test',**{'def':'test'})
bank=[data(x) for x in ['fertility','elderly','library']]
assert server.bank_eligible(bank)
assert not server.bank_eligible(bank[:2]); assert not server.bank_eligible([bank[0],bank[0],bank[1]])
assert not server.bank_eligible([dict(bank[0],verified=False)]+bank[1:])
assert server.bank_eligible([dict(x,category='인구') for x in bank])
with server.tx() as d:
 d['collection']={x['id']:{'id':x['id'],'status':'ok','data':x} for x in bank}
a=TestClient(server.app); assert a.post('/api/admin/login',json={'password':'test-only-password'}).status_code==200
assert a.get('/api/admin/data').json()['ready']
assert a.post('/api/admin/data',json={'action':'activate','confirm':'검토확정'}).status_code==200
assert a.post('/api/admin/update',json={'action':'mode','mode':'open'}).status_code==200
for r in server.REGIONS:
 for _ in range(100):
  ms=server.choose(r); assert len({m['id'] for m in ms})==3
  assert {m['direction'] for m in ms}=={'higher','lower'}
  assert all(m['other'] in server.REGIONS and m['other']!=r for m in ms)
for id in D:
 for direction in ('higher','lower'):
  assert server.question(D[id],direction).endswith('?')
assert '많을까요' in server.question(D['library'],'higher')
assert '적을까요' in server.question(D['library'],'lower')
assert '낮을까요' in server.question(D['fertility'],'lower')
c=TestClient(server.app);c.get('/api/state');s=c.post('/api/play',json={'action':'start','region':'서울'}).json()
for i in range(3):
 m=s['mission']; v,w=bank[[x['id'] for x in bank].index(m['id'])]['values'][0],bank[[x['id'] for x in bank].index(m['id'])]['values'][server.REGIONS.index(m['other'])]
 right='left' if (v<w if m['direction']=='lower' else v>w) else 'right'
 assert c.post('/api/play',json={'action':'visit','index':i}).status_code==200
 assert c.post('/api/play',json={'action':'grade','index':i,'choice':'left' if right=='right' else 'right'}).json()['feedback']=='wrong'
 assert c.post('/api/play',json={'action':'grade','index':i,'choice':right}).json()['feedback']=='correct'
 s=c.post('/api/play',json={'action':'next','index':i}).json()
assert c.post('/api/play',json={'action':'spin'}).status_code==200
assert c.post('/api/play',json={'action':'claim'}).status_code==200
assert c.post('/api/play',json={'action':'end'}).json()['ended']
assert c.post('/api/play',json={'action':'start','region':'경기'}).json()['ended']
assert c.post('/api/play',json={'action':'spin'}).status_code==409
assert sum(p['qty'] for p in a.get('/api/admin/state').json()['prizes'])==79
# Upgrade does not erase any claims but resets old incomplete nationwide questions.
old=TestClient(server.app);old.get('/api/state'); old.post('/api/play',json={'action':'start','region':'서울'})
with server.tx() as d:
 d['quiz_revision']='8.8'; d['players'][old.cookies.get('quest_player')]['missions'][0]['other']='전국'
assert old.get('/api/state').json()['stage']==0
assert c.get('/api/state').json()['ended']
assert sum(p['qty'] for p in a.get('/api/admin/state').json()['prizes'])==79
print('PASS: exact 3 indicators/2 categories, 5100 valid region-only questions, both directions, no duplicate prize, old nationwide session migration')
