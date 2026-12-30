"""Linux-only sparse-file integration. Never allocate a full 300 GiB file on Windows."""
import asyncio as a,sys,os,time,tempfile,shutil
from pathlib import Path
from storage import BLOCK,digest,encode
from engine import Session
from selftest import sha
G=1024**3
SIZE=300*G
N=SIZE//BLOCK
async def run(root):
    assert N==76800
    src=root/'large.bin';dst=root/'target';dst.mkdir()
    z=digest(bytes(BLOCK))
    hashes=[z]*N
    places=[0,1,1023,1024,32767,32768,38399,38400,65535,65536,300000000000//BLOCK,N-3,N-2,N-1]
    expected={i:os.urandom(BLOCK) for i in places}
    with src.open('wb') as f:
        f.truncate(SIZE)
        for i,b in expected.items():
            f.seek(i*BLOCK);f.write(b)
            hashes[i]=digest(b)
    raw=encode([[src.name,SIZE,hashes]])
    stage=dst/('.nexus-'+digest(raw)+'.part');stage.mkdir()
    partial=stage/src.name
    damaged={1,1024,32768,38400,65535,65536,300000000000//BLOCK,N-3,N-2,N-1}
    with partial.open('wb') as f:
        f.truncate(SIZE-123)
        for i,b in expected.items():
            f.seek(i*BLOCK)
            if i==N-1:f.write(b[:-123])
            elif i in damaged:f.write(b[:-1]+bytes([b[-1]^1]))
            else:f.write(b)
    print('Sparse logical source:',src.stat().st_size,'bytes; blocks',N,'manifest bytes',len(raw))
    print('Preseeded receiver length:',partial.stat().st_size,'corrupted or truncated block indices:',sorted(damaged))
    print('Initial allocated source bytes:',src.stat().st_blocks*512)
    tx=Session('send',src,local=True);tx.stripe.fec='off'
    st=a.create_task(tx.run());rt=r=None
    def mark(session):
        last=None
        def report(n):
            nonlocal last
            k=(session.state['phase'],n//(25*G))
            if k!=last: print(session.mode,k[0],n//G,'GiB',flush=True);last=k
            session.update(scanned=n)
        return report
    tx.report=mark(tx)
    try:
        async with a.timeout(1800):
            while not tx.state['ticket']:
                if st.done():raise RuntimeError(tx.state)
                await a.sleep(.2)
            assert tx.raw==raw
            r=Session('receive',dst,tx.state['ticket'],True);r.report=mark(r)
            rt=a.create_task(r.run())
            while tx.state['phase']!='Approve':
                if rt.done():raise RuntimeError(r.state)
                await a.sleep(.05)
            tx.accept=True
            await rt
            assert r.state['phase']=='Complete',r.state
            assert r.state['traffic']==len(damaged)*BLOCK==tx.state['traffic']
            assert r.state['done']==SIZE and r.state['reused']==SIZE-len(damaged)*BLOCK
            final=dst/src.name
            assert final.stat().st_size==SIZE
            with final.open('rb') as f:
                for i,b in expected.items():
                    f.seek(i*BLOCK);assert f.read(BLOCK)==b
            assert not stage.exists()
            print('PASS  Source scan, receiver resume scan and final BLAKE3 verification over 76,800 blocks each.')
            print('PASS  Reused bytes:',r.state['reused'],'QUIC file payload:',r.state['traffic'],'last byte at',SIZE-1)
            print('Final allocated bytes:',final.stat().st_blocks*512)
    finally:
        if r:r.cancel()
        tx.cancel()
        await a.gather(st,*([rt] if rt else []),return_exceptions=True)
if __name__=='__main__':
    if not sys.platform.startswith('linux'):raise SystemExit('Linux sparse-file test only')
    with tempfile.TemporaryDirectory() as d:
        path=Path(d)
        probe=path/'test'
        with probe.open('wb') as f:f.truncate(128*1024**2)
        if probe.stat().st_blocks*512>=BLOCK:raise SystemExit('Requires a sparse capable local filesystem')
        if shutil.disk_usage(path).free<512*1024**2:raise SystemExit('Insufficient test space')
        a.run(run(path))
