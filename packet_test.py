"""Packet limit on iroh's real sockets, without any network traffic."""
import asyncio as a,os,socket,sys,threading,time
import iroh,direct_link,packet_size as k

def options(handles):
    w=k._winsock();out=set()
    for s in handles:
        level=0 if k._udp(w,s)[0]==k.AF_INET else 41
        out.add((k._get(w,s,level,k.USER_MTU),k._get(w,s,level,k.DONT_FRAGMENT)))
    return out
def size_sent(s,n):
    try:s.sendto(b'x'*n,('192.0.2.1',9));return True
    except OSError as e:return e.winerror!=10040
def busy_pipe():
    # A blocked read on a pipe used to stall the search for sockets.
    r,w=os.pipe();threading.Thread(target=os.read,args=(r,1),daemon=True).start();time.sleep(.1)
    return w
async def main():
    pipe=busy_pipe();start=time.monotonic()
    ep=await iroh.Endpoint.bind(direct_link.endpoint_options(coordinate=False));bound=ep.bound_sockets()
    with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as other:
        other.bind(('0.0.0.0',0));before=other.getsockopt(0,k.USER_MTU)
        found=k.limit(bound)
        assert len(found)==len(bound) and options(found)=={(k.LIMIT,1)},(bound,options(found))
        assert other.getsockopt(0,k.USER_MTU)==before
        assert time.monotonic()-start<1.5
        os.write(pipe,b'x')
        print('PASS every iroh UDP socket is limited, other sockets are untouched')
        assert k.limit(bound,found,True)==found and options(found)=={(k.LIMIT,0)}
        assert k.limit(bound,found)==found and options(found)=={(k.LIMIT,1)}
        print('PASS splitting can be switched on and off')
        assert k.limit(['0.0.0.0:%d'%other.getsockname()[1]],found)==(other.fileno(),)
        other.setsockopt(0,k.DONT_FRAGMENT,1)
        assert size_sent(other,1200) and size_sent(other,1252) and not size_sent(other,1253)
        print('PASS replaced sockets are found again; QUIC packets fit and larger probes stay local')
    await ep.close()
    class Path:is_ip=True;remote_addr='198.51.100.7:4000'
    class Conn:
        def paths(self):return [Path]
    class End:
        def bound_sockets(self):return []
    real,direct_link.packet_size.restricted=k.restricted,lambda x:x.startswith('198.51.100.7')
    try:
        sizes=direct_link.Sizes(End(),['203.0.113.5:1']);await sizes.apply();assert not sizes.fragment
        sizes.failed=True;await sizes.apply();assert sizes.fragment
        await sizes.apply(Conn());assert sizes.fragment
        k.restricted=lambda x:False
        await sizes.apply(Conn());assert not sizes.fragment
    finally:k.restricted=real
    assert not k.restricted('127.0.0.1:9') and not k.restricted('nonsense:1') and not k.restricted('[::1]:9')
    print('PASS splitting is used only for a restricted address or after a failed attempt')
if sys.platform=='win32':a.run(main())
else:print('PASS not needed on this system')
