"""Ask Windows to stay awake during an active transfer. No power-plan edits."""
import os
CONTINUOUS=0x80000000
SYSTEM_REQUIRED=1

class Awake:
    def __init__(self,call=None):
        self.active=False
        self.failed=False
        self.call=call
        if call is None and os.name=='nt':
            import ctypes as ct
            self.call=ct.windll.kernel32.SetThreadExecutionState
            self.call.argtypes=[ct.c_uint32]
            self.call.restype=ct.c_uint32
    def request(self,want):
        if not self.call or want==self.active or (want and self.failed):return
        ok=self.call(CONTINUOUS|(SYSTEM_REQUIRED if want else 0))
        if ok:self.active=want
        self.failed=not bool(ok)
