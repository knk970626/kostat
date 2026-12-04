"""Synthetic v9.3 weighted draw, no streak exclusion, and backwards compatibility tests."""
from test_server import client, post, complete, server
from collections import Counter
from pathlib import Path

class Ticket:
    def __init__(self, value): self.value=value
    def randrange(self,n): assert 0<=self.value<n; return self.value

def forced_spin(c,value=0):
    old=server.rng
    try:
        server.rng=Ticket(value)
        r=post(c,'spin');assert r.status_code==200,r.text
        return r.json()['draw']
    finally:server.rng=old

def main():
    # Every integer ticket corresponds to exactly one unreserved item.
    d=server.initial();d['prizes'][0]['qty']=15
    d['players']['reserved']={'draw':{'id':'p1','claimed':False}}
    options=server.draw_options(d);assert [n for p,n in options]==[14,20,20,20]
    old=server.rng; counts=Counter()
    try:
        for ticket in range(74):
            server.rng=Ticket(ticket);i,p=server.weighted_draw(options);assert options[i][0]==p;counts[p['id']]+=1
    finally:server.rng=old
    assert counts=={'p1':14,'p2':20,'p3':20,'p4':20}
    d['draw_streak']={'id':'p1','count':2};assert [p['id'] for p,n in server.draw_options(d)]==['p1','p2','p3','p4']
    for p in d['prizes'][1:]:p['qty']=0
    assert [p['id'] for p,n in server.draw_options(d)]==['p1']
    d['prizes'][0]['qty']=1;assert not server.draw_options(d)
    # A prior v9.2 streak is ignored without changing existing state.
    with server.tx() as d:d['draw_streak']={'id':'p1','count':2}
    a=client();assert a.post('/api/admin/login',json={'password':'test-only-password'}).status_code==200
    assert a.post('/api/admin/update',json={'action':'mode','mode':'open'}).status_code==200
    c=complete(client());c2=complete(client());c3=complete(client())
    w1=forced_spin(c);assert w1['id']=='p1';assert forced_spin(c)==w1
    w2=forced_spin(c2);assert w2['id']=='p1';assert forced_spin(c2)==w2
    assert [x['id'] for x in c3.get('/api/state').json()['items']]==['p1','p2','p3','p4']
    w3=forced_spin(c3);assert w3['id']=='p1'
    for c_,w in [(c,w1),(c2,w2),(c3,w3)]:
        i=next(i for i,p in enumerate(w['items']) if p['id']==w['id']);n=len(w['items']);assert abs((w['angle']+(i+.5)*360/n)%360)<1e-8
        r=post(c_,'claim');assert r.status_code==200;receipt=r.json()['draw']['receipt'];assert post(c_,'claim').json()['draw']['receipt']==receipt
        assert post(c_,'end').status_code==200
    assert post(c,'restart').json()['stage']==0;complete(c);assert forced_spin(c)['id']=='p1'
    with server.tx() as d:
        assert d['draw_streak']=={'id':'p1','count':2};assert len(d['claims'])==3;assert [p['qty'] for p in d['prizes']]==[17,20,20,20]
    html=Path('index.html').read_text();assert '<h1>우리동네지표<br>DATA QUEST' in html and '<title>우리동네지표 DATA QUEST' in html
    assert '© 2026 KIMNAMKYUNG. All rights reserved.' in html
    print('PASS: exact stock weighting, reservation exclusion, all available prizes retained across devices despite repeated wins, idempotent draw, single prize fallback, wheel angle, prior database migration, title and copyright')
if __name__=='__main__':main()
