"""Many small files, nested Unicode paths and two independent transfers."""
from selftest import *
def dataset(root):
    root.mkdir()
    folder=root/'مشروع تجريبي'
    for i in range(1024):
        p=folder/('Set %02d'%(i%32))/('Part %d'%(i%7))/('ملف %d.bin'%i)
        p.parent.mkdir(parents=True,exist_ok=True)
        p.write_bytes(os.urandom(i*5))
    return folder
def test(root):
    pending=[]
    for i in range(2):
        src=dataset(root/str(i))
        dst=src.parent/'destination';dst.mkdir()
        s=Peer();r=Peer()
        s.call('start',mode='send',path=str(src),width=8,fec='off',local=True)
        ticket=s.wait(lambda x:x['ticket'])['ticket']
        r.start(dst,ticket)
        request=s.wait(lambda x:x['phase']=='Approve')
        assert request['peer']==r.call()['me']
        pending.append((src,dst,s,r,request['peer']))
    for src,dst,s,r,peer in pending:s.call('approve',peer=peer)
    for i,(src,dst,s,r,peer) in enumerate(pending):
        assert r.wait(lambda x:x['phase']=='Complete',timeout=300)['files']==1024
        expected={p.relative_to(src.parent):sha(p) for p in src.rglob('*') if p.is_file()}
        actual={p.relative_to(dst):sha(p) for p in dst.rglob('*') if p.is_file()}
        assert len(expected)==1024 and expected==actual
        print('PASS  pair',i+1,': 1,024 files with matching paths and hashes')
if __name__=='__main__':
    with tempfile.TemporaryDirectory() as d:
        try:test(Path(d))
        finally:
            for peer in peers:peer.kill()
