"""Optional diagnostic. Contacts the public relay to request an address. No files are sent via the relay."""
from selftest import *
from diagnostics import check_link
import asyncio
for delay in [True]:
 with tempfile.TemporaryDirectory() as d:
  root=Path(d);src=root/'inp';src.write_bytes(os.urandom(16384));dst=root/'recv';dst.mkdir()
  try:
   s=Peer();r=Peer()
   s.call('start',mode='send',path=str(src),local=False)
   ss=s.wait(lambda x:x['phase'] in ['Error','Waiting'],30)
   print('Public-network mode in isolated host:',ss['phase'],ss['error'])
   if ss['phase']=='Error':assert not ss['ticket']
   else: s.call('stop')
   end=time.monotonic()+15
   while not s.call()['finished']:
       if time.monotonic() > end: raise TimeoutError('Network session did not finish')
       time.sleep(.05)
   s.start(src)
   token=s.wait(lambda x:x['ticket'])['ticket']
   r.call('start',mode='receive',path=str(dst),local=True,ticket=token,review=True)
   who=s.wait(lambda x:x['phase']=='Approve')
   s.call('approve',peer=who['peer']);r.wait(lambda x:x['phase']=='Review')
   r.call('stop');r.wait(lambda x:x['finished']);assert not list(dst.iterdir())
   print('PASS  cancelled before accepting; no files written')
   r.start(dst,token)
   ask=s.wait(lambda x:x['phase']=='Approve')
   assert ask['peer']!=who['peer']
   s.call('approve',peer=ask['peer']);r.wait(lambda x:x['phase']=='Complete')
   assert sha(src)==sha(dst/src.name)
   print('PASS  same invitation after cancelled review, fresh peer approval and exact file')
  finally:
   for p in peers:p.kill()
