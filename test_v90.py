"""Repeated participation and fixed answer placement; synthetic/legacy demo data only."""
from test_server import client,post,complete,server

def main():
    a=client(); assert a.post('/api/admin/login',json={'password':'test-only-password'}).status_code==200
    assert a.post('/api/admin/update',json={'action':'mode','mode':'open'}).status_code==200
    adm=lambda:a.get('/api/admin/state').json()
    c=client(); c.get('/api/state'); s=post(c,'start',region='대구').json()
    assert s['mission']['order']==['left','right']
    with server.tx() as d:
        p=d['players'][c.cookies.get('quest_player')];p['missions'][0]['order']=['right','left']
    assert c.get('/api/state').json()['mission']['order']==['left','right']
    assert post(c,'restart').status_code==409
    assert post(c,'back',index=0).json()['stage']==0
    receipts=[]; tokens=[]
    for region in ('대구','서울','부산'):
        complete(c,region)
        assert post(c,'restart').status_code==409
        dr=post(c,'spin').json()['draw']; assert not dr['claimed']
        assert post(c,'restart').status_code==409
        dr=post(c,'claim').json()['draw']; receipts.append(dr['receipt'])
        assert post(c,'claim').json()['draw']['receipt']==receipts[-1]
        assert post(c,'end').json()['ended']; tokens.append(c.cookies.get('quest_player'))
        assert sum(p['qty'] for p in adm()['prizes'])==80-len(receipts)
        s=post(c,'restart').json(); assert s['stage']==0 and not s['ended'] and not s['draw']
        assert c.cookies.get('quest_player')!=tokens[-1]
        current=c.cookies.get('quest_player'); assert post(c,'restart').json()['stage']==0 and c.cookies.get('quest_player')==current
        assert post(c,'claim').status_code==409
    assert len(set(receipts))==3 and len(set(tokens))==3
    assert len(adm()['claims'])==3 and adm()['participants']==3
    # Original claims remain independently manageable after the phone starts a new round.
    assert a.post('/api/admin/update',json={'action':'deliver','receipt':receipts[0]}).status_code==200
    assert a.post('/api/admin/update',json={'action':'cancel','receipt':receipts[1]}).status_code==200
    assert sum(p['qty'] for p in adm()['prizes'])==78
    assert c.get('/api/state').json()['stage']==0
    assert a.post('/api/admin/update',json={'action':'mode','mode':'paused'}).status_code==200
    assert post(c,'start',region='서울').status_code==409
    for r in server.REGIONS:
        for _ in range(100):
            assert all(m['order']==['left','right'] for m in server.choose(r))
    print('PASS: repeat 3 rounds in one browser, fresh session, 3 distinct receipts, idempotent claim and restart, preserved prior claims, fixed choices (5100), paused mode')
if __name__=='__main__':main()
