"""Portable large-file manifest boundary checks. No 300 GiB allocation."""
import tempfile
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
from storage import BLOCK, Plan, Sink, Problem, encode, digest, validate_volume,capacity,MAX_FILES,LIMIT
from power import Awake,CONTINUOUS,SYSTEM_REQUIRED
def denied(action):
    try:action()
    except Problem:return
    raise AssertionError('Expected validation failure')
def large():
    h=digest(b'metadata-test')
    for size in (300_000_000_000,300*1024**3,300*1024**3+123):
        raw=encode([['bulk.dat',size,[h]*((size+BLOCK-1)//BLOCK)]])
        plan=Plan(raw)
        assert plan.blocks[-1][1]+plan.blocks[-1][2]==size
        assert plan.blocks[65536][1]==256*1024**3
        assert len(raw)<LIMIT
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            sink=Sink(root,plan)
            with patch('storage.volume_type',return_value='NTFS'),patch('storage.shutil.disk_usage',return_value=SimpleNamespace(free=size-1)):
                denied(sink.preview)
                assert not list(root.iterdir())
            with patch('storage.volume_type',return_value='exFAT'),patch('storage.shutil.disk_usage',return_value=SimpleNamespace(free=size)):
                assert sink.preview()['free']==size
            with patch('storage.volume_type',return_value='FAT32'):denied(sink.preview)
        print('PASS  metadata, offsets and simulated volume checks:',size,'bytes',len(plan.blocks),'blocks',len(raw),'manifest bytes')
    validate_volume('FAT32',2**32-1)
    denied(lambda:validate_volume('fat32',2**32))
    validate_volume('NTFS',300*1024**3)
    records=[['Game/Pack %06d.dat'%i,3*1024**2,[h]] for i in range(MAX_FILES)]
    raw=encode(records)
    plan=Plan(raw)
    assert len(plan.files)==100000 and plan.total==300000*1024**2
    assert len(raw)<LIMIT
    denied(lambda:Plan(encode(records+[records[0]])))
    print('PASS 100,000-file manifest in memory, rejects 100,001. No file payload in this test.')
def power_test():
    calls=[]
    guard=Awake(lambda flags:calls.append(flags) or 1)
    for want in [False,True,True,False,False,True,False]:guard.request(want)
    assert calls==[CONTINUOUS|SYSTEM_REQUIRED,CONTINUOUS]*2
    failed=Awake(lambda flags:0)
    failed.request(True)
    assert failed.failed and not failed.active
    print('PASS  simulated Windows wake and release calls, failure indication')
if __name__=='__main__':large();power_test()
