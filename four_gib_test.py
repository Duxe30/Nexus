"""Optional >4 GiB transfer. Uses two temporary files and about 8.1 GiB."""
from selftest import *
def main(base):
    if shutil.disk_usage(base).free<9*1024**3:raise RuntimeError('Allow 9 GiB free disk space in TEMP')
    source=base/'Beyond4GiB.dat'
    dest=base/'destination';dest.mkdir()
    with source.open('wb') as f:
        for i in range(1024):
            f.write(os.urandom(BLOCK))
        f.write(os.urandom(65539))
    n=source.stat().st_size
    print('Real source length:',n,'bytes. Starting two processes.')
    s,r=begin(source,dest)
    r.wait(lambda x:x['done']>=512*BLOCK,1800)
    r.kill();s.kill()
    assert not (dest/source.name).exists()
    part=next(dest.glob('.nexus-*.part'))/source.name
    with part.open('r+b') as fh:
        for i in range(19):
            fh.seek(i*23*BLOCK+2307)
            old=fh.read(1);fh.seek(-1,1);fh.write(bytes([old[0]^1]))
    match=0
    with source.open('rb') as f,part.open('rb') as p:
        while piece:=p.read(BLOCK):
            if len(piece)==BLOCK and f.read(BLOCK)==piece:match+=BLOCK
    print('Killed both applications after 2 GiB. Corrupted 19 saved blocks. Independently verified reusable bytes:',match)
    s,r=begin(source,dest)
    state=r.wait(lambda x:x['phase']=='Complete',1800)
    assert state['reused']==match and state['done']==n
    assert match+state['traffic']==n,(match,state)
    assert state['traffic']==s.wait(lambda x:x['phase']=='Complete')['traffic']
    original=sha(source)
    assert original==sha(dest/source.name)
    print('PASS 4 GiB + 65539 bytes; resumed payload bytes',state['traffic'],'matching SHA-256:',original)
if __name__=='__main__':
    with tempfile.TemporaryDirectory() as d:
        try:main(Path(d))
        finally:
            for peer in peers:peer.kill()
