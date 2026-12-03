"""Synthetic fixtures reproducing the labels displayed by the user's live diagnostics; not live API data."""
import auto_collect as ac
D={d['id']:d for d in ac.CATALOG}
def fixture(d,item,unit,code='A',values=None):
 return [dict(PRD_DE='2025',PRD_SE='Y',ORG_ID='101',TBL_ID=d['table'],TBL_NM=d['name'],C1=str(10+i),C1_NM=r,ITM_ID=code,ITM_NM=item,UNIT_NM=unit,DT=str(values[i] if values else (i+1)/10)) for i,r in enumerate(ac.REGIONS)]
f=D['fertility']; s=D['single']
compound='(합계출산율) 가임여자 1명당 명 (연령별 출산율) 해당 연령 여자인구 1천 명당 명'
fr=fixture(f,'합계출산율',compound)
assert len(ac.extract(fr,f))==1
assert not ac.extract(fixture(f,'연령별 출산율',compound),f)
assert not ac.extract(fixture(f,'합계출산율','해당 연령 여자인구 1천 명당 명'),f)
for unit in ['가임여자 1명당 명','가임여성 1명당 명',compound]:assert len(ac.extract(fixture(f,'합계출산율',unit),f))==1
sr=fixture(s,'1인가구비율<br>(A÷B×100)','%',values=[20+i for i in range(17)])
sr+=fixture(s,'1인가구<br>(A)','가구','B',values=[100+i for i in range(17)])
sr+=fixture(s,'일반가구<br>(B)','가구','C',values=[200+i for i in range(17)])
assert len(ac.extract(sr,s))==1
assert ac.extract(sr,s)[0]['values']==[20+i for i in range(17)]
assert not ac.extract(sr[1:],s)
assert not ac.extract(sr+sr[:1],s)
assert not ac.extract(fixture(s,'1인가구<br>(A)','%'),s)
assert not ac.extract(fixture(s,'1인가구비율(남자)','%'),s)
assert len(ac.extract(fixture(s,'1인가구비율&lt;br&gt;(A/B*100)','%'),s))==1
for d,rr in [(f,fr),(s,sr)]:
 ac.request_rows=lambda *args:rr
 assert ac.collect(d,'fake')['status']=='ok'
 diagnostic={};ac.extract(rr,d,diagnostic);print(d['id'],diagnostic)
print('PASS: compound fertility unit, explicit ratio with HTML and formula, raw counts and subgroup rejected, completeness and requery')
