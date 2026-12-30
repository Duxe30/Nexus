"""Helper connections: lost ones, strangers, repeated and early chunks."""
import asyncio as a,os,tempfile,time
from pathlib import Path
import iroh
from engine import Session
from direct_link import LANE,endpoint_options
from helpers import CHUNK,HELPERS,Collector
from storage import Problem
from selftest import sha

async def until(test,seconds=25):
    async with a.timeout(seconds):
        while not test():await a.sleep(.01)

async def case(root,kind):
    src=root/'src.dat';dst=root/'recv';dst.mkdir();src.write_bytes(os.urandom(60_000_000+7))
    tx=Session('send',src,local=True);tx.stripe.limit=0 if kind=='plain' else 15
    st=a.create_task(tx.run());rx=rt=other=None
    try:
        await until(lambda:tx.state['ticket'])
        rx=Session('receive',dst,tx.state['ticket'],True);rt=a.create_task(rx.run())
        await until(lambda:tx.state['phase']=='Approve');tx.accept=True
        await until(lambda:rx.state['lanes']==HELPERS and tx.pool and len(tx.pool.conns)==HELPERS)
        if kind=='one':
            await until(lambda:rx.state['done']>0);tx.pool.conns[0].close(9,b'cut')
            await until(lambda:tx.pool and len(tx.pool.conns)==HELPERS-1)
        if kind=='receiver side':
            await until(lambda:rx.state['done']>0)
            for c in rx.helpers.conns[:2]:c.close(9,b'cut')
        if kind=='all':
            await until(lambda:rx.state['done']>0)
            for c in list(tx.pool.conns):c.close(9,b'cut')
            await until(lambda:rx.state['phase']=='Reconnecting')
        if kind=='again':
            # Every connection dies three times in a row.
            for n in range(3):
                await until(lambda:tx.pool and len(tx.pool.conns)==HELPERS and rx.state['done']>n*8_000_000)
                for c in [*tx.pool.conns,tx.conn]:c.close(9,b'cut')
                await until(lambda:rx.state['phase']=='Reconnecting')
        if kind=='main':
            await until(lambda:rx.state['done']>0);rx.conn.close(9,b'cut')
            await until(lambda:rx.state['phase']=='Reconnecting')
        if kind=='stranger':
            other=await iroh.Endpoint.bind(endpoint_options(coordinate=False))
            c=await a.wait_for(other.connect(rx.addr,LANE),5)
            await a.wait_for(c.closed(),5)
            assert len(tx.pool.conns)==HELPERS
        if kind=='pause':
            await until(lambda:rx.state['done']>0);rx.paused=True
            await until(lambda:rx.state['phase']=='Paused');held=rx.state['done'];await a.sleep(1)
            assert rx.state['done']==held;rx.paused=False
        if kind=='limit':
            start=time.monotonic();moved=tx.stripe.moved;await a.sleep(2)
            rate=(tx.stripe.moved-moved)/(time.monotonic()-start)/1e6
            assert 12<rate<17,rate
        await until(rt.done)
        assert rx.state['phase']=='Complete' and sha(src)==sha(dst/src.name),rx.state
        if kind not in ('all','main','again'):assert rx.state['retries']==0,rx.state
        await until(st.done,8)
        assert tx.state['phase']=='Complete' and tx.pool is None and rx.helpers is None,tx.state
        print('PASS helpers:',kind,flush=True)
    finally:
        if rx:rx.cancel()
        tx.cancel()
        if other:await other.close()
        await a.gather(st,*([rt] if rt else []),return_exceptions=True)

async def chunks():
    box=Collector();got=[];out={}
    sizes=[CHUNK+5,3,0]
    box.early={0:[(1,0,b'abc')]};box.early_bytes=3
    async def feed():
        await a.sleep(.05)
        box.place(0,CHUNK,b'12345');box.place(0,CHUNK,b'XXXXX');box.place(0,0,b'z'*CHUNK)
        for bad in ((9,0,b'a'),(0,1,b'a'),(0,CHUNK*4,b'a'),(1,0,b'ab')):
            try:box.place(*bad)
            except Problem:continue
            raise AssertionError(bad)
    t=a.create_task(feed())
    async for lane,data in box.group(None,0,sizes,lambda n:got.append(n),2):out[lane]=data
    await t
    assert out=={0:b'z'*CHUNK+b'12345',1:b'abc',2:b''} and sum(got)==CHUNK+8 and box.next==1 and not box.early_bytes
    print('PASS repeated chunks counted once, early chunks kept, bad chunks refused')
async def main():
    await chunks()
    for group in (('plain','one','receiver side'),('all','main','stranger'),('pause','limit','again')):
        with tempfile.TemporaryDirectory() as d:
            for k in group:(Path(d)/k).mkdir()
            await a.gather(*(case(Path(d)/k,k) for k in group))
if __name__=='__main__':a.run(main())
