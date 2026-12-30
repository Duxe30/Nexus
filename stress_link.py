"""Loopback traffic with jitter, delayed packets, drops, duplication and short blackouts."""
from linktest import VirtualLink,wait,Session,iroh,a,os,sha,tempfile,Path
import random,time
class RoughLink(VirtualLink):
    def __init__(self,target):
        super().__init__(target)
        self.rng=random.Random(631)
        self.loop=a.get_running_loop()
        self.copies=self.late=0
        self.off=False
    def deliver(self,data,dest):
        if not self.off and not self.sock.is_closing(): self.sock.sendto(data,dest)
    def datagram_received(self,data,peer):
        if peer==self.target:
            dest=self.receiver
        else:
            if self.receiver and peer!=self.receiver:return
            self.receiver=peer;dest=self.target
        self.packets+=1
        if self.rng.random()<.018 or time.monotonic()<self.until:
            self.lost+=1;return
        delay=.005+self.rng.random()*.001
        if self.rng.random()<.014:
            self.late+=1;delay+=.017
        if dest:
            self.loop.call_later(delay,self.deliver,data,dest)
            if self.rng.random()<.01:
                self.copies+=1
                self.loop.call_later(delay+.002,self.deliver,data,dest)
async def run(root):
    f=root/'rough.bin';f.write_bytes(os.urandom(12*1024**2+77))
    dst=root/'download';dst.mkdir()
    s=Session('send',f,local=True);s.stripe.width=2
    t=a.create_task(s.run());r=u=transport=None
    try:
        await wait(lambda:s.state['ticket'])
        addr=iroh.EndpointTicket.from_string(s.state['ticket']).endpoint_addr()
        port=int(addr.direct_addresses()[0].split(':')[1])
        transport,wire=await a.get_running_loop().create_datagram_endpoint(
          lambda:RoughLink(('127.0.0.1',port)),local_addr=('127.0.0.1',0))
        alt=iroh.EndpointAddr(addr.id(),None,['127.0.0.1:'+str(transport.get_extra_info('sockname')[1])])
        r=Session('receive',dst,str(iroh.EndpointTicket.from_addr(alt)),True)
        u=a.create_task(r.run())
        await wait(lambda:s.state['phase']=='Approve')
        s.accept=True
        for threshold in (150,1600):
            await wait(lambda:wire.packets>threshold or u.done())
            wire.until=time.monotonic()+.35
            await a.sleep(.4)
        await a.wait_for(u,240)
        assert r.state['phase']=='Complete' and sha(f)==sha(dst/f.name),r.state
        assert wire.late and wire.copies and wire.lost
        print('PASS  jitter and two 350ms blackouts. UDP seen',wire.packets,'dropped',wire.lost,'duplicated',wire.copies,'extra delay',wire.late)
        print('SHA-256',sha(f))
    finally:
        s.cancel()
        if r:r.cancel()
        if transport:wire.off=True;transport.close()
        await a.gather(t,*([u] if u else []),return_exceptions=True)
if __name__=='__main__':
    with tempfile.TemporaryDirectory() as d:a.run(run(Path(d)))
