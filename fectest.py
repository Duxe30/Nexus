"""Disable one data stream per group after the header. Require XOR repair."""
import asyncio as a
import os, tempfile, time
from pathlib import Path
from linktest import wait
from engine import Session
from stripes import Stripe
from selftest import sha

class Fault(Stripe):
    hits=0
    async def push(self,stream,index,data):
        if index==1:
            self.hits+=1
            await stream.finish()
            return
        await super().push(stream,index,data)

async def test(root):
    f=root/'fec.dat'
    f.write_bytes(os.urandom(23*1024**2+13))
    dst=root/'out'
    dst.mkdir()
    s=Session('send',f,local=True)
    s.stripe=Fault()
    s.stripe.fec='on'
    s.stripe.limit=12
    t=a.create_task(s.run())
    r=u=None
    try:
        await wait(lambda:s.state['ticket'])
        r=Session('receive',dst,s.state['ticket'],True)
        u=a.create_task(r.run())
        await wait(lambda:s.state['phase']=='Approve')
        start=time.monotonic()
        s.accept=True
        await wait(u.done)
        assert r.state['phase']=='Complete',r.state
        assert r.state['recovered']==s.stripe.hits==2 and sha(f)==sha(dst/f.name)
        assert time.monotonic()-start>=1.8
        print('PASS  Two omitted payloads reconstructed across two groups. SHA-256:',sha(f))
        print('PASS  Pacing enabled, elapsed %.2f seconds.'%(time.monotonic()-start))
    finally:
        s.cancel()
        if r:r.cancel()
        await a.gather(t,*([u] if u else []))
if __name__=='__main__':
    with tempfile.TemporaryDirectory() as d:
        a.run(test(Path(d)))
