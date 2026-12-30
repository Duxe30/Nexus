"""Learn this computer's public UDP address with STUN (RFC 5389).

iroh asks its relays for the same fact on UDP 7842, which some networks drop.
The query leaves from the port the session will use, so the router keeps the
same mapping when iroh takes that port over.
"""
import os,queue,select,socket,struct,threading,time

SERVERS=(('stun.cloudflare.com',3478),('stun.l.google.com',19302),('stun1.l.google.com',19302),('stun.cloudflare.com',53))
COOKIE=0x2112A442

def request():
    tid=os.urandom(12)
    return tid,struct.pack('!HHI',1,0,COOKIE)+tid

def answer(data,tid):
    """Return (ip, port) from a matching binding response, otherwise None."""
    if len(data)<20 or data[:2]!=b'\x01\x01' or data[4:8]!=struct.pack('!I',COOKIE) or data[8:20]!=tid:return None
    pos=20
    while pos+4<=len(data):
        kind,size=struct.unpack('!HH',data[pos:pos+4]);value=data[pos+4:pos+4+size]
        if kind==0x20 and size==8 and len(value)==8 and value[1]==1:
            port,ip=struct.unpack('!HI',value[2:])
            return socket.inet_ntoa(struct.pack('!I',ip^COOKIE)),port^(COOKIE>>16)
        pos+=4+size+(-size%4)
    return None

def classify(found):
    # Two different servers must agree before the mapping is called stable.
    if len({peer[0] for peer in found})<2:return ''
    return 'open' if len(set(found.values()))==1 else 'varies'

def discover(seconds=3,servers=SERVERS):
    """Return dict(port=local port, address='ip:port' or None, nat='open'|'varies'|'').

    'varies' means the router picks a new port per destination (symmetric NAT).
    """
    with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as s:
        s.bind(('0.0.0.0',0));s.setblocking(False)
        port=s.getsockname()[1];targets=[];names=queue.Queue()
        def lookup(host,number):
            try:names.put(socket.getaddrinfo(host,number,socket.AF_INET,socket.SOCK_DGRAM)[0][4])
            except OSError:names.put(None)
        # A slow resolver must not delay the session beyond the deadline.
        for server in servers:threading.Thread(target=lookup,args=server,daemon=True).start()
        found={};end=time.monotonic()+seconds;resend=0;waiting=len(servers)
        while time.monotonic()<end and (waiting or len(found)<len(targets)):
            while not names.empty():
                peer=names.get();waiting-=1
                if peer:targets.append((peer,)+request());resend=0
            if time.monotonic()>=resend:
                resend=time.monotonic()+.5
                for peer,tid,packet in targets:
                    if peer not in found:
                        try:s.sendto(packet,peer)
                        except OSError:pass
            if len({p[0] for p in found})>=2:break
            if not select.select([s],[],[],.05)[0]:continue
            try:data,peer=s.recvfrom(2048)
            except OSError:continue  # Windows reports ICMP errors here.
            for known,tid,_ in targets:
                if peer==known and (got:=answer(data,tid)):found[peer]=got
    seen=list(found.values())
    return dict(port=port,address='%s:%d'%seen[0] if seen else None,nat=classify(found))
