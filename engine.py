"""One session, one approved peer at a time. QUIC via the Rust iroh binding."""
import asyncio as a
import os, time, struct
from pathlib import Path
import iroh
from stripes import Stripe
from storage import scan, Plan, Sink, Problem, check, LIMIT, Repairable

ALPN=b'nexus/pair/2'
def packed(n):
    return struct.pack('!I',n)
async def number(rx):
    return struct.unpack('!I',await rx.read_exact(4))[0]

def short(id):
    return str(id)[:16].upper()

def describe(c):
    for p in c.paths():
        if p.is_selected:
            return dict(route='Relay' if p.is_relay else 'Direct',rtt=p.rtt_ms)
    return dict(route='QUIC',rtt=c.rtt())

async def wait_for_local(work,tx,rx,*,cancellable=False):
    task=a.create_task(work)
    try:
        while not task.done():
            if not (await a.wait([task],timeout=3))[0]:
                await tx.write_all(b'P')
                await a.wait_for(rx.read_exact(1),15)
        return task.result()
    finally:
        # A UI confirmation has no disk side effects. Disk workers must finish
        # before another connection can access their staging area.
        if not task.done() and cancellable: task.cancel()
        await a.gather(task,return_exceptions=True)

class Session:
    def __init__(self,mode,path,ticket='',local=False):
        self.stripe=Stripe()
        self.mode=mode
        self.path=Path(path).absolute()
        self.ticket=ticket.strip()
        self.local=local
        self.stop=False
        self.review=False
        self.confirmed=False
        self.paused=False
        self.repairs=0
        self.accept=None
        self.client=None
        self.peer=None
        self.sink=None
        self.conn=None
        self.state=dict(mode=mode,recovered=0,lanes=0,loss=0,redundancy=0,fec_active=False,phase='Starting',done=0,total=0,traffic=0,
                        reused=0,blocks=0,scanned=0,name='',route='',rtt=None,
                        ticket='',local=local,error='',peer='',me='',output='')
    def update(self,**kw):
        self.state.update(kw)
    def report(self,n):
        check(not self.stop,'Stopped')
        self.update(scanned=n)
    def cancel(self):
        self.stop=True
        if self.conn:
            self.conn.close(0,b'stop')
    async def run(self):
        ep=None
        try:
            if self.mode=='send':
                self.update(phase='Hashing',name=self.path.name)
                self.raw=await a.to_thread(scan,self.path,self.report,
                    lambda size,count:self.update(total=size,files=count))
                self.plan=await a.to_thread(Plan,self.raw)
                self.update(total=self.plan.total,files=len(self.plan.files))
            else:
                check(self.mode=='receive' and self.path.is_dir(),'Choose a destination folder')
                try:
                    self.addr=iroh.EndpointTicket.from_string(self.ticket).endpoint_addr()
                except Exception:
                    raise Problem('Invalid invitation. Copy the full code.')
                if self.local:
                    check(self.addr.relay_url() is None and self.addr.direct_addresses()
                        and all(x.startswith('127.0.0.1:') for x in self.addr.direct_addresses()),
                        'Use a local invitation for this test')
            if self.stop: return
            self.update(phase='Starting QUIC')
            preset=iroh.preset_minimal() if self.local else iroh.preset_n0()
            ep=await iroh.Endpoint.bind(iroh.EndpointOptions(preset=preset,alpns=[ALPN]))
            self.update(me=short(ep.id()))
            if self.mode=='send':
                await self.serve(ep)
            else:
                await self.receive(ep)
        except Exception as e:
            if not self.stop:
                self.update(phase='Error',error=str(e)[:320] or type(e).__name__)
        finally:
            if self.sink: self.sink.unlock()
            if ep: await ep.close()
            if self.stop: self.update(phase='Stopped',ticket='')
    async def serve(self,ep):
        if self.local:
            port=next(s.rsplit(':',1)[-1] for s in ep.bound_sockets() if s.startswith('0.0.0.0:'))
            addr=iroh.EndpointAddr(ep.id(),None,['127.0.0.1:'+port])
        else:
            self.update(phase='Finding relay')
            try: await a.wait_for(ep.online(),10)
            except TimeoutError: pass
            addr=ep.addr()
            check(addr.relay_url() or addr.direct_addresses(),'No network path available. Check the connection and retry.')
        self.update(ticket=str(iroh.EndpointTicket.from_addr(addr)),phase='Waiting',
                    relay=bool(addr.relay_url()))
        pending=a.create_task(ep.accept_next())
        try:
            while not self.stop:
                if not (await a.wait([pending],timeout=.35))[0]:
                    if not self.local and not self.state['relay'] and ep.addr().relay_url():
                        self.update(ticket=str(iroh.EndpointTicket.from_addr(ep.addr())),relay=True)
                    continue
                inc=pending.result()
                if not inc: break
                pending=a.create_task(ep.accept_next())
                c=None
                try:
                    async with a.timeout(12):
                        c=await (await inc.accept()).connect()
                        self.conn=c
                        bi=await c.accept_bi()
                        tx,rx=bi.send(),bi.recv()
                        if await rx.read_exact(1)!=b'N': continue
                    remote=str(c.remote_id())
                    self.update(peer=short(remote),**describe(c))
                    if remote!=self.peer:
                        self.accept=None
                        self.update(phase='Approve')
                        until=time.monotonic()+120
                        while self.accept is None and time.monotonic()<until and not self.stop:
                            await tx.write_all(b'W')
                            await a.sleep(.7)
                            if c.close_reason() is not None: break
                        if not self.accept:
                            await tx.write_all(b'X')
                            await a.sleep(.25)
                            continue
                        self.peer=remote
                    self.update(phase='Connected',done=0)
                    await tx.write_all(b'M'+bytes([self.stripe.width])+packed(len(self.raw))+self.raw)
                    await self.upload(c,tx,rx)
                    if self.state['phase']=='Complete':
                        self.update(ticket='')
                        return
                except Problem:
                    raise
                except (iroh.IrohError,TimeoutError,EOFError):
                    if self.state['phase']=='Complete':
                        self.update(ticket='')
                        return
                finally:
                    if c: c.close(0,b'end')
                    self.conn=None
                    if self.state['phase']!='Complete':
                        self.update(phase='Waiting',peer='',route='',rtt=None)
        finally:
            pending.cancel()
            await a.gather(pending,return_exceptions=True)
    async def upload(self,c,tx,rx):
        while not self.stop:
            cmd=await a.wait_for(rx.read_exact(1),120)
            if cmd==b'P':
                await tx.write_all(b'P')
            elif cmd==b'G':
                count=await number(rx)
                if not 1<=count<=self.stripe.width: return
                ids=struct.unpack('!%dI'%count,await rx.read_exact(4*count))
                progress=int.from_bytes(await rx.read_exact(8),'big')
                self.update(phase='Sending',done=min(progress,self.plan.total),**describe(c))
                if any(i>=len(self.plan.blocks) for i in ids) or self.stop: return
                try:
                    await self.stripe.send_group(c,tx,ids,self)
                except (Problem,OSError):
                    await tx.write_all(b'X')
                    await a.sleep(.35)
                    raise Problem('Source changed or unreadable. Share again.')
            elif cmd==b'F':
                self.update(phase='Complete',done=self.plan.total)
                await tx.write_all(b'F')
                await a.sleep(.3)
                return
            else: return
    async def approval(self):
        self.update(phase='Review')
        while not self.stop and not self.confirmed:
            if self.conn is None or self.conn.close_reason() is not None:
                raise EOFError('Connection closed during review')
            await a.sleep(.15)
        check(not self.stop,'Stopped')
    async def receive(self,ep):
        delay=1
        previous=-1
        while not self.stop:
            c=None
            try:
                self.update(phase='Connecting',error='',route='',rtt=None)
                c=await a.wait_for(ep.connect(self.addr,ALPN),25)
                self.conn=c
                self.update(phase='Awaiting approval',peer=short(c.remote_id()),**describe(c))
                bi=await c.open_bi()
                tx,rx=bi.send(),bi.recv()
                await tx.write_all(b'N')
                while True:
                    tag=await a.wait_for(rx.read_exact(1),25)
                    if tag!=b'W': break
                check(tag==b'M','Request declined or expired')
                self.width=(await rx.read_exact(1))[0]
                check(1<=self.width<=8)
                size=await number(rx)
                check(0<size<=LIMIT)
                # Large manifests must not be forced through a single total
                # deadline on a slow link. Stop only when no bytes arrive.
                received=bytearray()
                while len(received)<size:
                    part=await a.wait_for(rx.read(min(262144,size-len(received))),90)
                    if not part:raise EOFError('Manifest interrupted')
                    received.extend(part)
                raw=bytes(received)
                del received
                if not self.sink:
                    plan=await a.to_thread(Plan,raw)
                    self.update(phase='Checking disk',name=plan.label,total=plan.total,files=len(plan.files))
                    self.sink=Sink(self.path,plan)
                    self.update(**await a.to_thread(self.sink.preview))
                else:
                    from storage import digest
                    check(digest(raw)==self.sink.plan.key,'Different source. Start another transfer.')
                if self.review and not self.confirmed:
                    await wait_for_local(self.approval(),tx,rx,cancellable=True)
                if not getattr(self,'prepared',False):
                    self.update(phase='Checking disk')
                    await wait_for_local(a.to_thread(self.sink.prepare,self.report),tx,rx)
                    self.prepared=True
                    self.update(reused=self.sink.saved,done=self.sink.saved)
                try:
                    await self.download(c,tx,rx)
                except Repairable:
                    if self.repairs or self.stop: raise
                    # Reconnect first so an in-flight keepalive response cannot be
                    # confused with a data header on the repair pass.
                    self.repairs+=1
                    self.update(done=self.sink.saved,phase='Reconnecting',error='Repairing changed blocks')
                    continue
                return
            except (iroh.IrohError,TimeoutError,EOFError) as e:
                if self.stop: return
                if self.state['done']>previous:
                    previous=self.state['done']
                    delay=1
                self.update(phase='Reconnecting',error='Link unavailable. Retrying in %ds.'%delay)
                for _ in range(delay*5):
                    if self.stop: return
                    await a.sleep(.2)
                delay=min(delay*2,15)
            finally:
                if c: c.close(0,b'end')
                self.conn=None
    async def download(self,c,tx,rx):
        s=self.sink
        missing=[i for i in range(len(s.plan.blocks)) if i not in s.done]
        for start in range(0,len(missing),self.width):
            while self.paused and not self.stop:
                self.update(phase='Paused')
                await tx.write_all(b'P')
                await a.wait_for(rx.read_exact(1),15)
                await a.sleep(.6)
            if self.stop: return
            batch=missing[start:start+self.width]
            self.update(phase='Receiving',**describe(c))
            await tx.write_all(b'G'+packed(len(batch))+b''.join(map(packed,batch))+s.saved.to_bytes(8,'big'))
            await self.stripe.get_group(c,rx,batch,self)
            self.update(**describe(c))
        if self.stop: return
        self.update(phase='Verifying',scanned=0)
        # Once the bytes are local, finishing must not depend on the peer staying up.
        async def keepalive():
            while True:
                await a.sleep(3)
                await tx.write_all(b'P')
                await rx.read_exact(1)
        ping=a.create_task(keepalive())
        try:
            await a.to_thread(s.verify,self.report,True)
        finally:
            ping.cancel()
            await a.gather(ping,return_exceptions=True)
        self.update(phase='Complete',output=str(s.final),error='')
        try:
            await tx.write_all(b'F')
            await a.wait_for(rx.read_exact(1),2)
        except Exception:
            pass
