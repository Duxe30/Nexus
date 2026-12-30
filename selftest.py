"""End-to-end integration test. Isolated temporary paths, no internet."""
import hashlib, json, os, subprocess, sys, tempfile, time, shutil
from pathlib import Path
from storage import BLOCK, Plan, Problem, encode, digest
ROOT=Path(__file__).resolve().parent
peers=[]
class Peer:
    def __init__(self):
        self.p=subprocess.Popen([sys.executable,'-B','-u',str(ROOT/'app.py'),'--pipe-test'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True)
        peers.append(self)
    def call(self,action='state',**args):
        self.p.stdin.write(json.dumps(dict(action=action,**args))+'\n')
        self.p.stdin.flush()
        out=json.loads(self.p.stdout.readline())
        if 'problem' in out: raise ValueError(out['problem'])
        return out
    def start(self,path,ticket=''):
        self.call('start',mode='receive' if ticket else 'send',path=str(path),ticket=ticket,local=True)
    def wait(self,pred,timeout=75):
        end=time.monotonic()+timeout
        while time.monotonic()<end:
            s=self.call()
            if pred(s): return s
            if s['phase']=='Error': raise RuntimeError(s['error'])
            time.sleep(.015)
        raise TimeoutError(s)
    def kill(self):
        if self.p.poll() is None:
            self.p.kill()
            self.p.wait(timeout=8)
def sha(p):
    with p.open('rb') as f: return hashlib.file_digest(f,'sha256').hexdigest()
def begin(src,dst,pause=False):
    s=Peer()
    s.start(src)
    ticket=s.wait(lambda x:x['ticket'])['ticket']
    r=Peer()
    r.start(dst,ticket)
    if pause: r.call('pause')
    req=s.wait(lambda x:x['phase']=='Approve')
    assert req['peer']==r.call()['me']
    s.call('approve',peer=req['peer'])
    return s,r
def test(root):
    src=root/'Sample'
    (src/'sub').mkdir(parents=True)
    dst=root/'received';dst.mkdir()
    f=src/'big.bin'
    with f.open('wb') as out:
        for i in range(48): out.write(os.urandom(BLOCK))
        out.write(b'tail'*111)
    (src/'sub'/'empty').touch()
    (src/'sub'/'تجربة.txt').write_bytes(b'Nexus'*108)
    total=sum(x.stat().st_size for x in src.rglob('*') if x.is_file())
    print('Input:',total,'bytes, 3 files. Two independent processes, iroh QUIC on loopback.',flush=True)
    s,r=begin(src,dst,True)
    r.wait(lambda x:x['phase']=='Paused')
    assert r.call()['done']==0
    print('PASS  Pairing and pause',flush=True)
    r.call('resume')
    v=r.wait(lambda x:x['done']>=6*BLOCK)
    assert v['route']=='Direct'
    r.kill()
    s.kill()
    part=next(dst.glob('.nexus-*.part'))/'Sample'/'big.bin'
    assert not (dst/src.name).exists()
    saved=part.stat().st_size
    assert 0<saved<total
    print('PASS  Forced termination of receiver and sender. Partial bytes:',saved,flush=True)
    with part.open('r+b') as out:
        out.seek(BLOCK+10)
        previous=out.read(1)
        out.seek(-1,1)
        out.write(bytes([previous[0]^1]))
    # Out-of-order writes may leave holes even when the file looks long.
    reusable=0
    with f.open('rb') as expected, part.open('rb') as candidate:
        while chunk:=expected.read(BLOCK):
            if candidate.read(BLOCK)==chunk: reusable+=len(chunk)
    s,r=begin(src,dst)
    res=r.wait(lambda x:x['phase']=='Complete')
    assert res['reused']==reusable and res['traffic']==total-res['reused'],res
    assert s.wait(lambda x:x['phase']=='Complete')['traffic']==res['traffic']
    for p in src.rglob('*'):
        if p.is_file(): assert sha(p)==sha(dst/p.relative_to(root))
    print('PASS  Restart with new invitation. One deliberately corrupted block repaired.')
    print('Verified reused bytes:',res['reused'],'| Received payload bytes:',res['traffic'])
    print('PASS  SHA-256 matches for every file including Unicode name and zero-byte file.')
    print('SHA-256 big.bin:',sha(f))
    s.kill();r.kill()
    dst2=root/'other';dst2.mkdir()
    s,r=begin(src/'sub'/'تجربة.txt',dst2)
    res=r.wait(lambda x:x['phase']=='Complete')
    assert sha(Path(res['output']))==sha(src/'sub'/'تجربة.txt')
    print('PASS  Single file.')
    s.kill();r.kill()
    for path in ['../bad','C:/bad','a/../../bad','CON.txt','a/b:stream','a/../x','x\\y']:
        try: Plan(encode([[path,0,[]]]))
        except Problem: continue
        raise AssertionError(path)
    print('PASS  Unsafe name rejection. TEST COMPLETE.')
if __name__=='__main__':
    try:
        with tempfile.TemporaryDirectory() as d:
            try: test(Path(d))
            finally:
                for peer in peers: peer.kill()
    except Exception:
        import traceback
        traceback.print_exc()
        sys.exit(1)
