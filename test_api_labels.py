"""Synthetic fixtures reproducing the labels displayed by the user's live diagnostics; not live API data."""
import auto_collect as ac
D={d['id']:d for d in ac.CATALOG}
def fixture(d,item,unit,code='A',values=None):
 return [dict(PRD_DE='2025',PRD_SE='A',ORG_ID='101',TBL_ID=d['table'],TBL_NM=d['name'],C1=str(10+i),C1_NM=r,ITM_ID=code,ITM_NM=item,UNIT_NM=unit,DT=str(values[i] if values else (i+1)/10)) for i,r in enumerate(ac.REGIONS)]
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

# Regression: annual response A is different from annual request Y.
for d, rr in [(f,fr),(s,sr)]:
 for period in ('A','Y'):
  assert len(ac.extract([{**r,'PRD_SE':period} for r in rr],d))==1
 for period in ('M','Q','S','F','',None):
  diagnostic={}
  assert not ac.extract([{**r,'PRD_SE':period} for r in rr],d,diagnostic)
  assert diagnostic['연간 주기 불일치']==len(rr)
 assert not ac.extract([{**r,'PRD_DE':'2024'} for r in rr],d)
 assert not ac.extract([{**r,'PRD_DE':'202512'} for r in rr],d)
 assert '응답 주기코드 A' in ac.summarize_rows(rr)
print('PASS: annual A/Y accepted, monthly/quarterly/half-year/nonannual and missing period rejected, strict 2025, actual period code in diagnostics')

# Regression for the display label in the actual diagnostic screenshot (spaced HTML).
for label in ['1인가구비율 < br > (A÷B×100)', '1인가구비율 &lt; br &gt; (A÷B×100)', '1인가구비율 < br / > (A / B * 100)', '1인가구비율<BR >（Ａ÷Ｂ×１００）', '1인가구비율<\u200b br > (A÷B×100)']:
    rr=fixture(s,label,'%',values=[20+i for i in range(17)])
    assert len(ac.extract(rr,s))==1,repr(label)
    assert ac.extract(rr,s)[0]['values']==[20+i for i in range(17)]
for label in ['1인가구 < br > (A)', '일반가구 < br > (B)', '1인가구비율(남자)', '1인가구비율(65세이상)', '1인가구비율 < br > (남자)']:
    assert not ac.extract(fixture(s,label,'%'),s),label
# Mixed table with the displayed row counts: synthetic values, not KOSIS values.
rr=fixture(s,'1인가구비율 < br > (A÷B×100)','%',values=[20+i for i in range(17)])
rr += [{**rr[0], 'C1':str(1000+i), 'C1_NM':'시군구'+str(i)} for i in range(229)]
rr += [{**rr[0], 'ITM_NM':'1인가구 < br > (A)', 'UNIT_NM':'가구','ITM_ID':'B'} for i in range(247)]
rr += [{**rr[0], 'ITM_NM':'일반가구 < br > (B)', 'UNIT_NM':'가구','ITM_ID':'C'} for i in range(247)]
assert len(rr)==740
diag={}; result=ac.extract(rr,s,diag)
assert len(result)==1 and diag['단위']==494 and diag['비교 계열']==1 and diag['채택 계열']==1
ac.request_rows=lambda *args:rr
assert ac.collect(s,'mock')['status']=='ok'
diag={};assert not ac.extract(fixture(s,'1인가구비율(남자)','%'),s,diag);assert '항목 원문/정규화 예시' in diag
print('PASS: spaced/escaped HTML and unicode, mixed 740-row synthetic response, strict ratio and diagnostic examples')
