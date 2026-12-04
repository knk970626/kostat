"""Synthetic regression fixtures, not live KOSIS values."""
import os,tempfile
from pathlib import Path
os.environ.update(QUEST_DB=str(Path(tempfile.mkdtemp())/'event.sqlite3'),QUEST_ADMIN_PASSWORD='test-only-password',QUEST_ALLOW_DEMO='0',QUEST_HTTPS='0',KOSIS_API_KEY='mock')
import auto_collect as ac
import server
from fastapi.testclient import TestClient
D={d['id']:d for d in ac.CATALOG}
def fixture(id,item,unit,code='I',dim=None):
 d=D[id]
 rows=[dict(PRD_DE='2025',PRD_SE='A',ORG_ID='101',TBL_ID=d['table'],TBL_NM=d['name'],C1=str(10+i),C1_NM=r,ITM_ID=code,ITM_NM=item,UNIT_NM=unit,DT=str(100+i)) for i,r in enumerate(ac.REGIONS)]
 if dim:
  for row in rows:row.update(C2='A',C2_NM=dim)
 return rows
for id,item,unit,dim in [('library','도서관 수(관)','',None),('heritage','지정등록유산 <br> (A+B+C+D)','개',None),('household_income','전가구 평균','만원','경상소득(전년도)'),('cpi_index','지수','2020=100.0','총지수')]:
 raw=fixture(id,item,unit,dim=dim)
 assert len(ac.extract(raw,D[id]))==1,id
 assert not ac.extract(raw[:-1],D[id]),id
 assert not ac.extract(raw+raw[:1],D[id]),id
 ac.request_rows=lambda *a:raw
 assert ac.collect(D[id],'mock')['status']=='ok',id
assert not ac.extract(fixture('library','총연면적(천㎡)',''),D['library'])
assert not ac.extract(fixture('library','도서관 수',''),D['library'])
assert not ac.extract(fixture('cpi_index','변동률','%'),D['cpi_index'])
assert not ac.extract(fixture('cpi_index','지수','2020=100.0','식료품'),D['cpi_index'])
assert not ac.extract(fixture('household_income','처분가능소득','만원'),D['household_income'])
assert not ac.extract(fixture('heritage','국가지정유산 <br> (A)','개'),D['heritage'])
assert not ac.extract(fixture('household_income','전가구 평균','만원',dim='처분가능소득(전년도)'),D['household_income'])
assert not ac.extract(fixture('household_income','전가구 중앙값','만원',dim='경상소득(전년도)'),D['household_income'])
assert {d['id'] for d in ac.CATALOG if d['category'] in ('소득과 소비','문화와 여가')}==ac.FIXED_IDS
# An existing DB with twenty successful results, two missing categories, and retired failures.
other=[d for d in ac.CATALOG if d['id'] not in ac.FIXED_IDS]; bycat={}
for d in other:bycat.setdefault(d['category'],[]).append(d)
with server.tx() as s:
 s['catalog_revision']='8.6';s['collection']={}
 for cat,ds in bycat.items():
  for d in ds[:2]:
   row=fixture(d['id'],d['aliases'][0],d['unit']);
   for i,req in enumerate(d.get('required',[]),2):
    for r in row:r.update({f'C{i}':'X',f'C{i}_NM':req.split('|')[0]})
   data=ac.extract(row,d)
   # Some fixtures need a smaller numeric range for percentages, use an explicit staged datum instead.
   v=dict(id=d['id'],name=d['name'],category=cat,year=2025,verified=True,values=list(range(1,18)),margin=d['margin'],digits=d['digits'],unit=d['unit'],national=None,url=d['url'],source='mock',tip='mock',**{'def':'mock'})
   s['collection'][d['id']]={'id':d['id'],'status':'ok','data':v}
 s['collection']['cpi']={'id':'cpi','status':'failed','reason':'old'};s['collection']['library']={'id':'library','status':'failed','reason':'old'}
 s['prizes'][0]['qty']=19
c=TestClient(server.app);assert c.post('/api/admin/login',json={'password':'test-only-password'}).status_code==200
before=c.get('/api/admin/data').json();assert before['count']==20 and before['categories']==10 and before['ready'] and len(before['fixed_missing'])==4
assert 'cpi' not in before['results'] and 'library' not in before['results']
# The 20 validated indicators alone must activate and open, with 10 categories.
assert c.post('/api/admin/data',json={'action':'activate','confirm':'검토확정'}).status_code==200
assert c.post('/api/admin/update',json={'action':'mode','mode':'open'}).status_code==200
for region in server.REGIONS:
 for _ in range(100):
  missions=server.choose(region)
  assert len(missions)==len({server.BYID[m['id']]['category'] for m in missions})==3
assert c.get('/api/admin/state').json()['prizes'][0]['qty']==19
assert c.post('/api/admin/update',json={'action':'mode','mode':'closed'}).status_code==200
# Below 3 cannot activate; unverified and incomplete data cannot activate.
bank=list(server.POOL)
assert server.bank_eligible(bank[:3])
assert not server.bank_eligible(bank[:2])
assert not server.bank_eligible([dict(bank[0],verified=False)]+bank[1:])
assert not server.bank_eligible([dict(bank[0],values=bank[0]['values'][:-1])]+bank[1:])
for id,item,unit,dim in [('library','도서관 수(관)','',None),('heritage','지정등록유산 <br> (A+B+C+D)','개',None),('household_income','전가구 평균','만원','경상소득(전년도)'),('cpi_index','지수','2020=100.0','총지수')]:
 raw=fixture(id,item,unit,dim=dim);ac.request_rows=lambda *args:raw
 response=c.post('/api/admin/data',json={'action':'collect','id':id,'retry':True});assert response.status_code==200,response.text
 s=response.json();assert s['results'][id]['status']=='ok',s['results'][id]
 assert s['ready']
assert s['count']==24 and s['categories']==12 and s['ready']
assert c.post('/api/admin/data',json={'action':'activate','confirm':'검토확정'}).status_code==200
assert c.post('/api/admin/update',json={'action':'mode','mode':'open'}).status_code==200
assert c.get('/api/admin/state').json()['prizes'][0]['qty']==19
print('PASS: exact fixed selection, embedded library count, total CPI, reject wrong series, existing 20 retained, 20/10 and 24/12 activation, stock preserved')
