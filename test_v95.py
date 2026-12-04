from test_server import client,post,complete,server
from copy import deepcopy

def main():
    a=client(); assert a.post('/api/admin/login',json={'password':'test-only-password'}).status_code==200
    adm=lambda:a.get('/api/admin/state').json()
    upd=lambda **b:a.post('/api/admin/update',json=b)
    reset=lambda:upd(action='reset_test',confirm='모의테스트 초기화',rev=adm()['rev'])
    # Synthetic verified fixture; no live API data used.
    bank=[dict(deepcopy(p),verified=True) for p in server.DATA]
    coll={p['id']:{'id':p['id'],'status':'ok','data':p} for p in bank}
    with server.tx() as d:
        d['collection']=deepcopy(coll);d['active_bank']=deepcopy(bank);server.set_bank(bank);d['bank_hash']=server.BANK_HASH
    assert adm()['bank_count']==3
    s=adm();items=s['prizes'];items[0]['qty']=12;items[1]['qty']=27;items[2]['name']='시험 경품';assert upd(action='save',rev=s['rev'],prizes=items).status_code==200
    orig=deepcopy(adm()['prizes']);assert upd(action='mode',mode='open').status_code==200
    assert reset().status_code==409
    cs=[complete(client()) for _ in range(5)]
    for c in cs:assert post(c,'spin').status_code==200
    receipts=[]
    for c in cs[:3]:
        r=post(c,'claim');assert r.status_code==200;receipts.append(r.json()['draw']['receipt'])
    assert upd(action='deliver',receipt=receipts[0]).status_code==200
    assert upd(action='cancel',receipt=receipts[1]).status_code==200
    assert upd(action='mode',mode='closed').status_code==200
    assert adm()['participants']==5 and len(adm()['claims'])==3
    assert sum(p['held'] for p in adm()['prizes'])==2
    assert client().post('/api/admin/update',json={'action':'reset_test','confirm':'모의테스트 초기화','rev':adm()['rev']}).status_code==401
    assert upd(action='reset_test',confirm='bad',rev=adm()['rev']).status_code==400
    assert upd(action='reset_test',confirm='모의테스트 초기화',rev=-1).status_code==409
    r=reset();assert r.status_code==200,r.text
    s=adm();assert s['participants']==0 and s['claims']==[] and s['prizes']==orig and s['mode']=='closed' and s['bank_count']==3
    with server.tx() as d:assert d['active_bank']==bank and d['collection']==coll
    assert post(cs[3],'claim').status_code==409
    assert reset().status_code==200 and adm()['prizes']==orig
    assert upd(action='mode',mode='open').status_code==200
    c=complete(cs[0]);assert post(c,'spin').status_code==200 and post(c,'claim').status_code==200
    assert adm()['participants']==1
    print('PASS: reset auth, closed-only, revision, stock restoration incl. pending/delivered/cancelled, hold clearing, custom prizes, exact bank/collection preservation, repeat reset, stale session and new round')
if __name__=='__main__':main()
