import os,tempfile,concurrent.futures,time
from pathlib import Path
os.environ['QUEST_DB']=str(Path(tempfile.mkdtemp())/'test.sqlite3')
os.environ['QUEST_ADMIN_PASSWORD']='test-only-password'
os.environ['QUEST_HTTPS']='0'
os.environ['QUEST_ALLOW_DEMO']='1'
from fastapi.testclient import TestClient
import server

def client():return TestClient(server.app)
def post(c,a,**kw):return c.post('/api/play',json={'action':a,**kw})
def complete(c,region='부산'):
    s=c.get('/api/state').json(); assert 'stock' not in s and all('qty' not in p for p in s['items'])
    s=post(c,'start',region=region).json()
    for i in range(3):
        assert s['index']==i and not s['visited'] and s['result'] is None
        assert post(c,'grade',index=i,choice='left').status_code==409
        assert post(c,'next',index=i).status_code==409
        s=post(c,'visit',index=i).json(); assert s['visited']
        m=s['mission']; d=server.BYID[m['id']]; v=d['values'][server.REGIONS.index(region)]; w=d['national'] if m['other']=='전국' else d['values'][server.REGIONS.index(m['other'])]; correct='left' if (v<w if m.get('direction')=='lower' else v>w) else 'right'
        s=post(c,'grade',index=i,choice='right' if correct=='left' else 'left').json(); assert s['feedback']=='wrong'
        s=post(c,'grade',index=i,choice=correct).json(); assert s['result']['correct']==correct
        s=post(c,'next',index=i).json()
    assert s['stage']==2
    return c

def main():
    a=client(); assert a.get('/api/admin/state').status_code==401
    assert a.post('/api/admin/login',json={'password':'bad'}).status_code==401
    assert a.post('/api/admin/login',json={'password':'test-only-password'}).status_code==200
    adm=lambda:a.get('/api/admin/state').json()
    assert sum(p['qty'] for p in adm()['prizes'])==80
    assert adm()['mode']=='closed'
    closed=client();closed.get('/api/state');assert post(closed,'start',region='서울').status_code==409
    assert a.get('/api/admin/qr',params={'url':'https://example.org/'}).content.startswith(b'\x89PNG')
    assert client().get('/api/admin/qr',params={'url':'https://example.org/'}).status_code==401
    assert a.post('/api/admin/update',json={'action':'mode','mode':'open'}).status_code==200
    assert client().post('/api/admin/update',json={'action':'reset','confirm':'초기화'}).status_code==401
    # v7.1: first mission can return to region selection; later missions cannot.
    b=client(); b.get('/api/state'); start=post(b,'start',region='경기').json(); assert start['index']==0
    assert post(b,'visit',index=0).json()['visited']
    back=post(b,'back',index=0).json(); assert back['stage']==0 and not back['visited'] and back['result'] is None
    start=post(b,'start',region='서울').json(); assert start['region']=='서울' and not start['visited']
    m=start['mission']; di=server.BYID[m['id']]; v=di['values'][0]; w=di['national'] if m['other']=='전국' else di['values'][server.REGIONS.index(m['other'])]
    post(b,'visit',index=0); post(b,'grade',index=0,choice='left' if (v<w if m.get('direction')=='lower' else v>w) else 'right'); assert post(b,'next',index=0).json()['index']==1
    assert post(b,'back',index=1).status_code==409
    # 90 independent mobile sessions, 80 available prizes; each draw and claim atomic
    def one(i):
        c=complete(client(),server.REGIONS[i%17]);r=post(c,'spin')
        if r.status_code!=200:return False
        draw=r.json()['draw'];assert draw and not draw['claimed'];assert post(c,'spin').json()['draw']['id']==draw['id']
        r=post(c,'claim'); assert r.status_code==200 and r.json()['draw']['claimed']; receipt=r.json()['draw']['receipt'];assert post(c,'claim').json()['draw']['receipt']==receipt
        assert post(c,'end').json()['ended'];assert post(c,'start',region='서울').json()['ended'];return True
    # Start all before spinning so no start is rejected due to exhaustion
    with concurrent.futures.ThreadPoolExecutor(max_workers=12) as ex: cs=list(ex.map(lambda i:complete(client(),server.REGIONS[i%17]),range(85)))
    def claim_one(c):
        r=post(c,'spin');
        if r.status_code==409:return False
        assert r.status_code==200;dr=r.json()['draw'];assert post(c,'spin').json()['draw']['id']==dr['id']; x=post(c,'claim').json()['draw']; assert x['claimed']; assert post(c,'claim').json()['draw']['receipt']==x['receipt'];assert post(c,'end').json()['ended'];assert post(c,'start',region='서울').json()['ended'];return True
    with concurrent.futures.ThreadPoolExecutor(max_workers=16) as ex: results=list(ex.map(claim_one,cs))
    assert sum(results)==80; s=adm();assert len(s['claims'])==80 and sum(p['qty'] for p in s['prizes'])==0;assert len({c['receipt'] for c in s['claims']})==80
    for name in server.NAMES:assert sum(c['name']==name for c in s['claims'])==20
    assert a.post('/api/admin/update',json={'action':'reset','confirm':'초기화'}).status_code==409
    for c in s['claims']:assert a.post('/api/admin/update',json={'action':'deliver','receipt':c['receipt']}).status_code==200
    assert all(c.get('/api/state').json()['draw']['delivered'] for c,won in zip(cs,results) if won)
    assert a.post('/api/admin/update',json={'action':'reset','confirm':'초기화'}).status_code==200
    assert adm()['mode']=='closed'
    assert a.post('/api/admin/update',json={'action':'mode','mode':'open'}).status_code==200
    s=adm();ps=s['prizes'];ps[0]['qty']=1
    for p in ps[1:]:p['qty']=0
    assert a.post('/api/admin/update',json={'action':'save','rev':s['rev'],'prizes':ps}).status_code==200
    c=complete(client()); c2=complete(client()); x=post(c,'spin').json();assert len(x['draw']['items'])==1;assert post(c2,'spin').status_code==409;assert adm()['prizes'][0]['qty']==1
    with server.tx() as d:
        for p in d['players'].values():
            if p['draw']:p['draw']['expires']=time.time()-1
    assert c.get('/api/state').json()['draw'] is None
    assert a.post('/api/admin/update',json={'action':'mode','mode':'paused'}).status_code==200
    assert post(c2,'spin').status_code==409
    assert a.post('/api/admin/update',json={'action':'mode','mode':'open'}).status_code==200
    assert post(c2,'spin').status_code==200
    assert a.post('/api/admin/update',json={'action':'mode','mode':'closed'}).status_code==200
    x=post(c2,'claim');assert x.status_code==200
    receipt=x.json()['draw']['receipt'];assert x.json()['draw']['claimed_at'] and not x.json()['draw']['delivered'];assert adm()['prizes'][0]['qty']==0
    assert a.post('/api/admin/update',json={'action':'cancel','receipt':receipt}).status_code==200
    assert adm()['prizes'][0]['qty']==1
    assert a.post('/api/admin/update',json={'action':'cancel','receipt':receipt}).status_code==409
    assert a.post('/api/admin/update',json={'action':'deliver','receipt':receipt}).status_code==409
    assert c2.get('/api/state').json()['draw']['cancelled']
    assert post(c2,'claim').status_code==409
    assert a.post('/api/admin/update',json={'action':'reset','confirm':'초기화'}).status_code==200
    print('PASS: event mode, QR authentication and PNG, claim cancellation and stock recovery')
    print('PASS: 85 concurrent participants, 80 claims, 20 each, no oversell, idempotent claim, access control, hold/expiry, stock change, mission lock, reset')
if __name__=='__main__':main()
