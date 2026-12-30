"""Optional scale test. Needs 2.2 GiB free disk, no internet."""
from selftest import *
def large(root):
    f=root/'OneGiB.bin'
    with f.open('wb') as out:
        for i in range(256):out.write(os.urandom(BLOCK))
    dst=root/'received';dst.mkdir()
    s,r=begin(f,dst)
    start=time.monotonic()
    res=r.wait(lambda x:x['phase']=='Complete',timeout=900)
    elapsed=time.monotonic()-start
    assert res['blocks']==256 and sha(f)==sha(dst/f.name)
    print('PASS 1 GiB transfer. 256 blocks. SHA-256:',sha(f))
    print('Approval to verification %.1f seconds (loopback only)'%elapsed)
if __name__=='__main__':
    with tempfile.TemporaryDirectory() as d:
        try: large(Path(d))
        finally:
            for peer in peers:peer.kill()
