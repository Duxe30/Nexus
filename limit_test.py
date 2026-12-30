"""Offline rate controls, measured in decimal MB/s across concurrent streams."""
import asyncio as a
import os, tempfile, time
from pathlib import Path
from linktest import wait
from engine import Session
from limits import parse_limit
from stripes import Stripe
from selftest import sha

class Counter:
    def __init__(self):
        self.size=0
    async def write_all(self,block):
        self.size+=len(block)
    async def finish(self):
        pass

async def test(root):
    for text,expected in [('0',0),('٣٫٥',3.5),('۴,۲۵',4.25),('.01',.01),('1024',1024)]:
        assert parse_limit(text)==expected
    for text in ('',' ','nan','-1','inf','0.001','1024.01','5MB','2e4'):
        try:parse_limit(text)
        except ValueError:continue
        raise AssertionError(text)
    print('PASS  Decimal and Arabic input, boundaries and invalid entries.')
    stripe=Stripe()
    stripe.limit=2
    lanes=[Counter() for _ in range(5)]
    start=time.monotonic()
    await a.gather(*(stripe.push(lane,i,bytes(800000)) for i,lane in enumerate(lanes)))
    duration=time.monotonic()-start
    assert duration>=1.99 and all(l.size==800000 for l in lanes)
    print('PASS  Shared 2 MB/s over five streams, 4 MB in %.3f s.'%duration)
    stripe.limit=.01
    c=Counter()
    tasks=[a.create_task(stripe.push(c,i,bytes(100000))) for i in range(9)]
    await a.sleep(.08)
    assert c.size<900000
    stripe.limit=0
    await a.wait_for(a.gather(*tasks),2)
    assert c.size==900000
    print('PASS  Active slow reservations released by setting 0.')
    f=root/'rate.bin'
    f.write_bytes(os.urandom(10_000_000))
    dst=root/'received';dst.mkdir()
    s=Session('send',f,local=True)
    s.stripe.limit=5
    s.stripe.fec='off'
    jobs=[a.create_task(s.run())]
    r=None
    try:
        await wait(lambda:s.state['ticket'])
        r=Session('receive',dst,s.state['ticket'],True)
        jobs.append(a.create_task(r.run()))
        await wait(lambda:s.state['phase']=='Approve')
        s.accept=True
        await wait(lambda:s.state['phase']=='Sending')
        start=time.monotonic()
        await wait(lambda:s.state['phase']=='Complete')
        duration=time.monotonic()-start
        await wait(lambda:r.state['phase']=='Complete')
        assert duration>=1.94 and sha(f)==sha(dst/f.name)
        print('PASS  QUIC loopback at 5 MB/s cap, 10 MB in %.3f s, %.3f MB/s effective, SHA-256 matched.'%(duration,10/duration))
    finally:
        s.cancel()
        if r:r.cancel()
        await a.gather(*jobs)
if __name__=='__main__':
    with tempfile.TemporaryDirectory() as d:
        a.run(test(Path(d)))
