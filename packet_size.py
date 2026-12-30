"""Keep QUIC packets inside what home routers really pass.

iroh probes for larger packets, up to 1480 bytes. Some routers cannot forward
those and answer without naming a size, so Windows drops the limit for that
address to 1006 bytes and refuses every QUIC packet (1200 bytes or more) to it
for minutes. The direct path then opens and dies, or never opens. iroh's Python
API has no setting for this, so the limit is put on its UDP sockets instead.
"""
import ctypes,socket,sys,threading

LIMIT=1280      # Largest IP packet sent. QUIC needs 1228 on IPv4 and 1248 on IPv6.
DONT_FRAGMENT,PATH_MTU,USER_MTU=14,73,76
AF_INET,AF_INET6,SOCK_DGRAM=2,23,2
SOCKET_ACCESS=0x16019f    # Rights Windows gives every socket handle, but no pipe or file.

def _winsock():
    w=ctypes.WinDLL('ws2_32')
    handle,ptr,num=ctypes.c_size_t,ctypes.c_void_p,ctypes.c_int
    w.getsockname.argtypes=[handle,ptr,ctypes.POINTER(num)]
    w.getsockopt.argtypes=[handle,num,num,ptr,ctypes.POINTER(num)]
    w.setsockopt.argtypes=[handle,num,num,ptr,num]
    return w

def _get(w,s,level,name):
    value,size=ctypes.c_int(),ctypes.c_int(4)
    return value.value if w.getsockopt(s,level,name,ctypes.byref(value),ctypes.byref(size))==0 else None

def _set(w,s,level,name,number):
    value=ctypes.c_int(number)
    return w.setsockopt(s,level,name,ctypes.byref(value),4)==0

def _udp(w,s):
    """(family, port) when this handle is a bound UDP socket of this process."""
    name,size=ctypes.create_string_buffer(128),ctypes.c_int(128)
    if w.getsockname(s,name,ctypes.byref(size))!=0 or _get(w,s,0xffff,0x1008)!=SOCK_DGRAM:return None
    return int.from_bytes(name.raw[:2],'little'),int.from_bytes(name.raw[2:4],'big')

def _sockets():
    """Socket handles of this process, by a query that cannot block.

    Asking an arbitrary handle for its socket name can wait forever: a pipe that
    another thread is reading holds the request until its read finishes.
    """
    query=ctypes.WinDLL('ntdll').NtQueryObject
    query.argtypes=[ctypes.c_size_t,ctypes.c_int,ctypes.c_void_p,ctypes.c_ulong,ctypes.c_void_p]
    query.restype=ctypes.c_long
    basic=(ctypes.c_ulong*14)()
    for s in range(4,1<<17,4):
        if query(s,0,basic,56,None)==0 and basic[1]==SOCKET_ACCESS:yield s

def limit(bound,known=(),fragment=False,seconds=2):
    """Run _limit, but never let it hold up a session."""
    if sys.platform!='win32':return ()
    out=[()]
    def work():out[0]=_limit(bound,known,fragment)
    t=threading.Thread(target=work,daemon=True);t.start();t.join(seconds)
    return out[0]

def _limit(bound,known,fragment):
    """Limit our UDP sockets bound to these addresses; return their handles.

    `known` handles are checked first, and all handles are searched only when
    they no longer match: iroh replaces its sockets when the network changes.
    `fragment` lets Windows split packets, for an address it already restricts.
    """
    w=_winsock()
    want={(AF_INET6 if x.startswith('[') else AF_INET,int(x.rsplit(':',1)[1])) for x in bound}
    def apply(s):
        found=_udp(w,s)
        if found not in want:return None
        level=0 if found[0]==AF_INET else 41
        for name,value in ((USER_MTU,LIMIT),(DONT_FRAGMENT,0 if fragment else 1)):
            if _get(w,s,level,name)!=value and not _set(w,s,level,name,value):return None
        return found
    if known and {apply(s) for s in known}==want:return tuple(known)
    done={}
    for s in _sockets():
        found=apply(s)
        if found:done[found]=s
        if len(done)==len(want):break
    return tuple(done.values())

def restricted(address):
    """Whether Windows currently refuses full QUIC packets to 'ip:port'. Sends nothing."""
    if sys.platform!='win32':return False
    host,port=address.rsplit(':',1);v6=host.startswith('[')
    try:
        with socket.socket(socket.AF_INET6 if v6 else socket.AF_INET,socket.SOCK_DGRAM) as s:
            s.connect((host.strip('[]'),int(port)))
            return s.getsockopt(41 if v6 else 0,PATH_MTU)<(1248 if v6 else 1228)
    except (OSError,ValueError):return False
