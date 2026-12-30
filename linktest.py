"""Simulate faults on a private UDP path. No access to external networks."""
import asyncio as a
import os, tempfile, time
from pathlib import Path
import iroh
from engine import Session
from selftest import sha

class VirtualLink(a.DatagramProtocol):
    def __init__(self,target):
        self.target=target
        self.receiver=None
        self.packets=self.lost=0
        self.until=0
    def connection_made(self,transport):
        self.sock=transport
    def datagram_received(self,data,peer):
        if peer==self.target:
            dest=self.receiver
        else:
            if self.receiver and peer!=self.receiver: return
            self.receiver=peer
            dest=self.target
        self.packets+=1
        if self.packets%100==0 or time.monotonic()<self.until:
            self.lost+=1
        elif dest: self.sock.sendto(data,dest)

async def wait(fn):
    async with a.timeout(100):
        while not fn(): await a.sleep(.005)

async def test(root):
    f=root/'probe.bin'
    with f.open('wb') as out:
        for i in range(32): out.write(os.urandom(1024*1024))
    dst=root/'download';dst.mkdir()
    s=Session('send',f,local=True)
    t=a.create_task(s.run())
    r=u=transport=None
    try:
        await wait(lambda:s.state['ticket'])
        addr=iroh.EndpointTicket.from_string(s.state['ticket']).endpoint_addr()
        port=int(addr.direct_addresses()[0].split(':')[1])
        transport,wire=await a.get_running_loop().create_datagram_endpoint(
          lambda:VirtualLink(('127.0.0.1',port)),local_addr=('127.0.0.1',0))
        alt=iroh.EndpointAddr(addr.id(),None,['127.0.0.1:'+str(transport.get_extra_info('sockname')[1])])
        r=Session('receive',dst,str(iroh.EndpointTicket.from_addr(alt)),True)
        u=a.create_task(r.run())
        await wait(lambda:s.state['phase']=='Approve')
        s.accept=True
        await wait(lambda:r.state['done']>=4194304 or u.done())
        assert not u.done(),r.state
        print('Direct QUIC. Disconnecting after',r.state['done'],'bytes.',flush=True)
        wire.until=time.monotonic()+.6
        r.conn.close(77,b'simulated connection loss')
        await wait(lambda:r.state['phase']=='Reconnecting' or u.done())
        assert not u.done(),r.state
        await wait(lambda:u.done())
        assert r.state['phase']=='Complete',r.state
        assert wire.lost>0 and sha(f)==sha(dst/f.name)
        print('PASS  Automatic reconnection and SHA-256. UDP datagrams seen:',wire.packets,'dropped:',wire.lost)
    finally:
        s.cancel()
        if r:r.cancel()
        if transport:transport.close()
        await a.gather(t,*([u] if u else []))
if __name__=='__main__':
    with tempfile.TemporaryDirectory() as d:
        a.run(test(Path(d)))
