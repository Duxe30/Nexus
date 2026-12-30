"""Public address discovery against local fake STUN servers."""
import socket,struct,threading,time
import public_addr as p

class Server:
    def __init__(self,reply):
        self.s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM);self.s.bind(('127.0.0.1',0));self.reply=reply;self.count=0
        self.addr=self.s.getsockname();threading.Thread(target=self.run,daemon=True).start()
    def run(self):
        while True:
            try:data,peer=self.s.recvfrom(999)
            except OSError:return
            self.count+=1
            for out in self.reply(self,data[8:20]):self.s.sendto(out,peer)
def packet(tid,ip,port,extra=b''):
    body=extra+struct.pack('!HHBBHI',0x20,8,0,1,port^(p.COOKIE>>16),struct.unpack('!I',socket.inet_aton(ip))[0]^p.COOKIE)
    return struct.pack('!HHI',0x101,len(body),p.COOKIE)+tid+body
def fixed(ip,port,extra=b''):return lambda s,tid:[packet(tid,ip,port,extra)]
def run(*replies,seconds=1.6):
    servers=[Server(r) for r in replies]
    # Distinct loopback names are not portable, so compare by address and port.
    try:return p.discover(seconds,[s.addr for s in servers]),servers
    finally:
        for s in servers:s.s.close()
got,_=run(fixed('198.51.100.7',31968));assert got['address']=='198.51.100.7:31968' and got['nat']=='',got
got,_=run(fixed('198.51.100.7',31968,struct.pack('!HH3sx',0x8022,3,b'abc')));assert got['address']=='198.51.100.7:31968'
print('PASS address parsed, single server never claims a stable mapping')
got,s=run(lambda s,tid:[] if s.count<2 else [packet(tid,'198.51.100.7',4000)]);assert got['address']=='198.51.100.7:4000' and s[0].count>=2
print('PASS lost request is repeated')
bad=lambda s,tid:[b'',b'\x01\x01',packet(b'x'*12,'203.0.113.9',9),packet(tid,'203.0.113.9',9)[:26],b'\x01\x01\x00\x04'+struct.pack('!I',p.COOKIE)+tid+b'\x00\x20\x00\x00']
start=time.monotonic();got,_=run(bad,lambda s,tid:[]);assert got['address'] is None and got['nat']=='' and time.monotonic()-start<2.5,got
print('PASS malformed, mismatched and silent replies ignored within the deadline')
def verdict(a,b):return p.classify({('192.0.2.1',1):a,('192.0.2.2',1):b})
assert verdict(('198.51.100.7',5),('198.51.100.7',5))=='open' and verdict(('198.51.100.7',5),('198.51.100.7',6))=='varies'
assert p.classify({('192.0.2.1',1):('198.51.100.7',5),('192.0.2.1',2):('198.51.100.7',5)})==''
print('PASS stable and per-destination mappings told apart')
got=p.discover(.6,[('name.invalid',3478)]);assert got['address'] is None and 1024<=got['port']<=65535
print('PASS offline name lookup leaves a usable port')
real=socket.getaddrinfo
def slow(host,*a,**k):
    if host=='slow.invalid':time.sleep(8)
    return real(host,*a,**k)
socket.getaddrinfo=slow
try:
    s=Server(fixed('198.51.100.7',31968));start=time.monotonic()
    got=p.discover(1.2,[('slow.invalid',3478),s.addr]);took=time.monotonic()-start
finally:socket.getaddrinfo=real
assert got['address']=='198.51.100.7:31968' and took<2,(got,took)
print('PASS slow name server cannot hold the session')
