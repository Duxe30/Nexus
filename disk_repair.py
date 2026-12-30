"""Inject disk errors on disposable data; the real engine handles recovery."""
import tempfile, os, asyncio as a, errno
from pathlib import Path
from unittest.mock import patch
from storage import Sink, BLOCK, Plan, encode, digest
from engine import Session
from selftest import sha
from reliability import until

async def run(root,kind):
    src=root/'Data.bin';dst=root/'recv';dst.mkdir()
    src.write_bytes(os.urandom(3*BLOCK+37))
    s=Session('send',src,local=True);s.stripe.fec='off'
    original=Sink.store
    hits=[]
    def inject(sink,i,data):
        if kind=='write' and len(sink.done)==2 and not hits:
            hits.append(i)
            raise OSError(errno.ENOSPC,'simulated disk full during transfer')
        original(sink,i,data)
        if len(sink.done)==4:
            if kind=='extra':
                (sink.stage/'not-expected.txt').touch()
            if kind=='always' or (kind=='once' and not hits):
                hits.append(i)
                with (sink.stage/src.name).open('r+b') as out:
                    old=out.read(1);out.seek(0)
                    out.write(bytes([old[0]^1]))
    t=a.create_task(s.run());r=u=None
    async def receive():
        nonlocal r,u
        r=Session('receive',dst,s.state['ticket'],True);u=a.create_task(r.run())
        await until(lambda:s.state['phase']=='Approve' and s.state['peer']==r.state['me'])
        s.accept=True
        await until(u.done,40)
    try:
        await until(lambda:s.state['ticket'])
        with patch.object(Sink,'store',inject):
            await receive()
            if kind=='write':
                assert r.state['phase']=='Error' and not (dst/src.name).exists()
                saved=r.state['done'];assert saved>0
                await receive()
                assert r.state['reused']==saved
            if kind in ('always','extra'):
                assert r.state['phase']=='Error' and not (dst/src.name).exists(),r.state
                if kind=='always': assert len(hits)==2 and r.repairs==1
                print('PASS  Kept incomplete data unpublished:',kind);return
            assert r.state['phase']=='Complete' and sha(dst/src.name)==sha(src),r.state
            if kind=='once':
                assert r.repairs==1 and r.state['traffic']==src.stat().st_size+BLOCK
            print('PASS  Matched SHA-256 after fault:',kind,'bytes received on last run',r.state['traffic'])
    finally:
        s.cancel()
        if r:r.cancel()
        await a.gather(t,*([u] if u else []),return_exceptions=True)
async def test():
    for kind in ['once','always','extra','write']:
        with tempfile.TemporaryDirectory() as d:await run(Path(d),kind)
    n=150*1024**3
    p=Plan(encode([['reserve.bin',n,[digest(b'mock')]*(n//BLOCK)]]))
    assert p.blocks[-1][1]+BLOCK==p.total==n
    print('PASS  Metadata-only simulation for 150 GiB:',len(p.blocks),'blocks, last offset',p.blocks[-1][1])
if __name__=='__main__':a.run(test())
