"""Run inside the API container. All new fixture rows use a rolled-back transaction."""
from contextlib import contextmanager
import api
from db import engine, run, uid, now, create, one, HTTPException
from resources import model, snapshot

def expect_denied(fn):
    try:
        fn()
    except HTTPException as exc:
        assert exc.status_code in (403,409,422)
        return
    raise AssertionError("expected access denial")

def test_policy():
    with engine.connect() as c:
        transaction=c.begin()
        original=api.tx
        @contextmanager
        def use_connection():
            yield c
        api.tx=use_connection
        try:
            def person(level, parent=None):
                k=uid()
                run(c,"insert into members(id,name,display,pw,lvl,parent,prefs,ts) values(%s,%s,%s,'!',%s,%s,'{}',%s)",k,k,k,level,parent and parent["id"],now())
                return one(c,"select * from members where id=%s",k)
            top=person(0)
            lead,other=person(1,top),person(1,top)
            owner,peer=person(2,lead),person(2,lead)
            room=uid()
            run(c,"insert into rooms(id,owner,title,goal,snap,files,status,updated) values(%s,%s,'sample','test','{}','[]','complete',%s)",room,owner['id'],now())
            for x in (top,lead,owner):
                assert room in [r['id'] for r in api.desk(dict(x))['rooms']]
            for x in (peer,other):
                assert room not in [r['id'] for r in api.desk(dict(x))['rooms']]
                expect_denied(lambda:api.detail(room,x))
            for x in (top,lead,other,peer):
                expect_denied(lambda:api.command(room,dict(cmd=uid(),op="rename",text="test"),x))
            print("PASS scope: self/parent/root readable; peer/other denied; owner-only writes")
            k=lead['id']
            m=create(c,k,"model","fixture",dict(model='fixture',protocol='chat',url='https://example.org'),uid())
            s=create(c,k,'skill','sample',dict(prompt='ok'))
            h,e=[create(c,k,'expert',name,dict(model=m,skills=[s],role=name)) for name in ['host','reviewer']]
            t=create(c,k,'team','test',dict(host=h,experts=[e]))
            expect_denied(lambda:api.delete(e,lead))
            expect_denied(lambda:api.share(dict(id=t,target=other['id']),lead))
            api.share(dict(id=t,target=owner['id']),lead)
            receiver=api.desk(dict(owner))
            assert not receiver['items']
            grant=receiver['shares'][0]['id']
            api.receive(grant,{'op':'accepted'},owner)
            receiver=api.desk(dict(owner))
            assert not any('cred' in a or 'key' in a['data'] or 'url' in a['data'] for a in receiver['items'])
            clone=next(a for a in receiver['items'] if a['kind']=='team')
            a=snapshot(c,owner['id'],clone['id'])
            ref=a['host']['model']
            assert model(c,owner['id'],ref)['id']==m
            api.receive(grant,{'op':'revoked'},lead)
            expect_denied(lambda:model(c,owner['id'],ref))
            print("PASS optional team adoption and revocation; no model keys or URLs copied")
        finally:
            api.tx=original
            transaction.rollback()
        assert not one(c,'select id from members where id=%s',top['id'])
        print("PASS rollback")

if __name__=='__main__':
    test_policy()
