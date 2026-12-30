"""Small integration matrix: real QUIC transfers and synthetic faults kept separate."""
from selftest import *
from storage import Sink,scan
from unittest.mock import patch
from stripes import Stripe
from types import SimpleNamespace
import asyncio as a
from diagnostics import check_link
from engine import ALPN
import iroh
def scenario(root,width,fec,files):
    src=root/('payload-%d'%width);src.mkdir()
    for i,n in enumerate(files):
        folder=src/'ملفات'/'nested';folder.mkdir(exist_ok=True,parents=True)
        (folder/('File %d.txt'%i)).write_bytes(os.urandom(n))
    out=root/('out%d'%width);out.mkdir()
    s=Peer();r=Peer()
    s.call('start',mode='send',path=str(src),width=width,fec=fec,local=True)
    t=s.wait(lambda x:x['ticket'])['ticket']
    r.call('start',mode='receive',path=str(out),local=True,ticket=t,review=True)
    who=s.wait(lambda x:x['phase']=='Approve')
    try:s.call('approve',peer='wrong')
    except ValueError:pass
    else: raise AssertionError('stale peer approved')
    s.call('approve',peer=who['peer'])
    r.wait(lambda x:x['phase']=='Review')
    assert not list(out.iterdir())
    r.call('confirm')
    res=r.wait(lambda x:x['phase']=='Complete')
    assert res['total']==sum(files)
    for p in src.rglob('*'):
        if p.is_file(): assert sha(p)==sha(out/p.relative_to(root))
    print('PASS  width',width,'FEC',fec,'files',len(files),'bytes',sum(files),'stale peer refused, confirmation before write')
    s.kill();r.kill()
def disk(root):
    p=root/'random';p.write_bytes(os.urandom(65536))
    t=root/'disk';t.mkdir()
    data=Plan(scan(p,lambda x:None))
    dest=Sink(t,data)
    def denied(fn):
        try:fn()
        except Problem:return
        raise AssertionError('Unexpected acceptance')
    with patch('storage.shutil.disk_usage',return_value=SimpleNamespace(free=0)):
        denied(lambda:dest.prepare(lambda n:None))
    denied(lambda:Sink(t,data).lock())
    dest.unlock()
    dest.prepare(lambda n:None)
    denied(lambda:dest.store(0,b'bad'))
    dest.store(0,p.read_bytes())
    (dest.stage/p.name).write_bytes(b'changed')
    denied(lambda:dest.verify(lambda n:None,True))
    dest.unlock()
    assert not dest.final.exists()
    print('PASS  simulated disk full, concurrent writer lock, corrupted block and final corruption checks')
def auto():
    s=Stripe()
    c=SimpleNamespace(stable_id=lambda:1)
    for tx,loss,expected in [(100,0,False),(200,2,True),(400,4,True),(600,4,False)]:
        c.stats=lambda:SimpleNamespace(udp_tx_datagrams=tx,lost_packets=loss)
        assert s.choose(c,4)==expected
    print('PASS  synthetic loss threshold on/off')
async def distinct():
    endpoints=[]
    try:
        for host in ['127.0.0.2','127.0.0.3']:
            endpoints.append(await iroh.Endpoint.bind(iroh.EndpointOptions(
                preset=iroh.preset_minimal(),relay_mode=iroh.RelayMode.disabled(),alpns=[ALPN],bind_addr=host+':0')))
        one,two=endpoints
        target=next(x for x in one.bound_sockets() if x.startswith('127.0.0.2:'))
        ticket=str(iroh.EndpointTicket.from_addr(iroh.EndpointAddr(one.id(),None,[target])))
        payload=os.urandom(1024*1024)
        async def server():
            c=await (await (await one.accept_next()).accept()).connect()
            assert str(c.remote_id())==str(two.id())
            b=await c.accept_bi()
            await b.send().write_all(await b.recv().read_exact(len(payload)))
            await c.closed()
        async def client():
            c=await two.connect(iroh.EndpointTicket.from_string(ticket).endpoint_addr(),ALPN)
            assert str(c.remote_id())==str(one.id())
            b=await c.open_bi()
            await b.send().write_all(payload)
            assert payload==await b.recv().read_exact(len(payload))
            c.close(0,b'')
        await a.wait_for(a.gather(server(),client()),15)
        print('PASS  QUIC ticket, authenticated 1 MiB echo over two distinct loopback addresses')
    finally:
        await a.gather(*(ep.close() for ep in endpoints))
if __name__=='__main__':
    with tempfile.TemporaryDirectory() as d:
        try:
            root=Path(d)
            disk(root);auto()
            for args in [(1,'off',[0]),(2,'on',[BLOCK-1,BLOCK,1,16]),(4,'auto',[BLOCK+1,3,200]),(8,'on',list(range(32)))]:
                scenario(root,*args)
            assert a.run(check_link(False))['local']
            print('PASS  built-in local diagnostic')
            a.run(distinct())
        finally:
            for peer in peers:peer.kill()
