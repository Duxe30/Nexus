"""Integration tests for disconnects, one-to-one pairing and interrupted groups."""
import os, asyncio as a, tempfile, time
from pathlib import Path
from engine import Session
from selftest import sha
from storage import BLOCK
from stripes import Stripe

async def until(test, seconds=18):
    async with a.timeout(seconds):
        while not test():
            await a.sleep(.02)

async def case(root,kind):
    src=root/'src.dat';dst=root/'recv';dst.mkdir()
    with src.open('wb') as fp:
        for i in range(5): fp.write(os.urandom(BLOCK))
        fp.write(b'end')
    tx=Session('send',src,local=True);rt=None;rx=None
    st=a.create_task(tx.run())
    entered=a.Event();gate=a.Event()
    class Interrupt(Stripe):
        async def push(self,stream,index,data):
            if index==2 and not entered.is_set():
                entered.set()
                await gate.wait()
            await super().push(stream,index,data)
    if kind=='group':
        tx.stripe=Interrupt()
        tx.stripe.fec='off'
    try:
        await until(lambda:tx.state['ticket'])
        rx=Session('receive',dst,tx.state['ticket'],True)
        rx.review=kind=='review'
        if kind=='group':rx.helper_count=0   # Lanes on the main connection.
        if kind=='paused':rx.paused=True
        rt=a.create_task(rx.run())
        await until(lambda:tx.state['phase']=='Approve')
        tx.accept=True
        if kind=='review':
            await until(lambda:rx.state['phase']=='Review')
            rx.conn.close(71,b'lost while reviewing')
            await a.sleep(4)
            assert rx.state['phase']!='Review' or rx.conn.close_reason() is None,'review stuck with dead connection'
            await until(lambda:rx.state['phase']=='Review' and rx.conn and rx.conn.close_reason() is None)
            assert not list(dst.iterdir())
            rx.confirmed=True
        if kind=='paused':
            await until(lambda:rx.state['phase']=='Paused')
            rx.conn.close(71,b'paused link lost')
            await until(lambda:rx.state['phase']=='Reconnecting')
            await until(lambda:rx.state['phase']=='Paused')
            assert rx.state['done']==0
            rx.paused=False
        if kind=='group':
            await until(entered.is_set)
            await a.sleep(1.0)
            tx.conn.close(71,b'cut mid group')
            gate.set()
            await until(lambda:rx.state['phase']=='Reconnecting')
            assert rx.state['done']>=BLOCK,'completed lanes lost when another lane stalls'
            print('Saved ahead of incomplete lane:',rx.state['done'])
        await until(rt.done)
        assert rx.state['phase']=='Complete',rx.state
        assert sha(src)==sha(dst/src.name)
        print('PASS',kind,'interruption and SHA-256 verified.')
    finally:
        gate.set()
        if rx:rx.cancel()
        tx.cancel()
        await a.gather(st,*([rt] if rt else []),return_exceptions=True)
async def test():
    failed=[]
    for kind in ['review','paused','group']:
        try:
            with tempfile.TemporaryDirectory() as d:
                await case(Path(d),kind)
        except Exception as e:
            print('FAILED',kind,repr(e));failed.append(kind)
    if failed:raise AssertionError(failed)
if __name__=='__main__':a.run(test())
