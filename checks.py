from selftest import *
def safety(root):
    path=root/'sample';path.write_bytes(b'hello')
    dest=root/'dest';dest.mkdir()
    s=Peer();s.start(path)
    ticket=s.wait(lambda x:x['ticket'])['ticket']
    r=Peer();r.start(dest,ticket)
    peer=s.wait(lambda x:x['phase']=='Approve')['peer']
    s.call('deny',peer=peer)
    r.wait(lambda x:x['phase']=='Error')
    assert not list(dest.iterdir())
    print('PASS  Denied peer gets no files.',flush=True)
    s.kill();r.kill()
    (dest/path.name).write_bytes(b'original')
    s,r=begin(path,dest)
    err=r.wait(lambda x:x['phase']=='Error')
    assert 'already exists' in err['error'] and (dest/path.name).read_bytes()==b'original'
    print('PASS  Existing destination not overwritten.',flush=True)
    s.kill();r.kill()
    (dest/path.name).unlink()
    s,r=begin(path,dest,True)
    r.wait(lambda x:x['phase']=='Paused')
    path.write_bytes(b'world')
    r.call('resume')
    v=r.wait(lambda x:x['phase']=='Error')
    assert 'changed' in v['error'] and not (dest/path.name).exists()
    print('PASS  Changed source refused before publishing destination.',flush=True)
try:
 with tempfile.TemporaryDirectory() as d:
  try:safety(Path(d))
  finally:
   for q in peers:q.kill()
except Exception:raise
