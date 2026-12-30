"""Original Windows Python source tree in ../Nexus or pass it as first argument."""
import os,sys,json,subprocess,time,tempfile,hashlib
from pathlib import Path
class Worker:
    def __init__(self,folder):
        self.p=subprocess.Popen([sys.executable,'-B','-u','app.py','--pipe-test'],cwd=folder,
            stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True)
    def call(self,action='state',**kw):
        self.p.stdin.write(json.dumps(dict(action=action,**kw))+'\n');self.p.stdin.flush()
        result=json.loads(self.p.stdout.readline())
        if 'problem' in result or result.get('phase')=='Error':raise RuntimeError(result.get('problem') or result['error'])
        return result
    def wait(self,pred):
        end=time.monotonic()+60
        while time.monotonic()<end:
            state=self.call()
            if pred(state):return state
            time.sleep(.025)
        raise TimeoutError()
    def close(self):
        if self.p.poll() is None:self.p.kill()
        self.p.wait()
def trial(src,dst,folder,old):
    s=Worker(folder);r=Worker(folder)
    try:
        s.call('start',mode='send',local=True,path=str(src),limit=2 if old else 0,width=1,fec='off')
        ticket=s.wait(lambda x:x['ticket'])['ticket']
        r.call('start',mode='receive',path=str(dst),ticket=ticket,local=True)
        ask=s.wait(lambda x:x['phase']=='Approve')
        s.call('approve',peer=ask['peer'])
        if old:
            mid=r.wait(lambda x:x['done']>=4194304)
            assert mid['done']<src.stat().st_size
            print('1.2.1 progress at forced stop',mid['done'])
        else:
            outcome=r.wait(lambda x:x['phase']=='Complete')
            assert outcome['route']=='Direct' and outcome['reused']>=4194304
            assert outcome['traffic']+outcome['reused']==src.stat().st_size
            assert hashlib.sha256(src.read_bytes()).digest()==hashlib.sha256((dst/src.name).read_bytes()).digest()
            print('PASS same source and destination, new Direct sessions. Reused',outcome['reused'],'new',outcome['traffic'],'SHA-256 matched')
    finally:
        r.close();s.close()
with tempfile.TemporaryDirectory() as d:
    root=Path(d);src=root/'file.dat';dst=root/'recv';dst.mkdir()
    src.write_bytes(os.urandom(18*1024**2+5))
    trial(src,dst,sys.argv[1] if len(sys.argv)>1 else 'Nexus',True)
    trial(src,dst,'next',False)
