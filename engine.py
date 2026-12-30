"""One session, one approved peer at a time. QUIC via the Rust iroh binding."""
import asyncio as a
import os, time, struct
from pathlib import Path
import iroh
from stripes import Stripe,batches,SMALL,MAX_BUNDLE,MAX_IDS
from storage import digest
from storage import scan, Plan, Sink, Problem, check, LIMIT, Repairable

from helpers import Pool,Collector,HELPERS,MOST_HELPERS,WORTH
from direct_link import (ALPN,LANE,Sizes,describe,open_endpoint,decode,addresses,available,
                         binding,invitation,coordinator,punch,guard,
                         NoDirect,PUNCH_TIME,UNREACHABLE,BLOCKED,VARIES)
CONNECT_TIMEOUT=20
MAX_FAILURES=4
PUNCH_ROUNDS=3
RESUME_ROUNDS=12
def packed(n):
    return struct.pack('!I',n)
async def number(rx):
    return struct.unpack('!I',await rx.read_exact(4))[0]

def short(id):
    return str(id)[:16].upper()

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
        self.prefetch=None
        self.modern=False
        self.list_buf=bytearray()
        self.list_key=None
        self.extra=""
        self.accept=None
        self.client=None
        self.peer=None
        self.sink=None
        self.conn=None
        self.endpoint=None
        self.pool=None              # Sender side of the helper connections.
        self.helpers=None           # Receiver side.
        self.helper_count=HELPERS
        self.state=dict(mode=mode,ip_paths=0,recovered=0,lanes=0,list_total=0,list_done=0,retries=0,early=0,modern=False,loss=0,redundancy=0,fec_active=False,phase='Starting',done=0,total=0,traffic=0,
                        reused=0,blocks=0,scanned=0,name='',route='',rtt=None,nat='',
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
        ep=keeper=None
        try:
            bind=binding(self.extra) if self.mode=='send' and not self.local else None
            if self.mode=='send':
                self.update(phase='Hashing',name=self.path.name)
                self.raw=await a.to_thread(scan,self.path,self.report,
                    lambda size,count:self.update(total=size,files=count))
                self.plan=await a.to_thread(Plan,self.raw)
                self.update(total=self.plan.total,files=len(self.plan.files))
            else:
                check(self.mode=='receive' and self.path.is_dir(),'Choose a destination folder')
                self.addr=decode(self.ticket,self.local)
            if self.stop: return
            self.update(phase='Starting QUIC')
            try:
                ep,nat=await open_endpoint(bind,self.local)
            except iroh.IrohError:
                raise Problem('تعذّر فتح منفذ UDP. تأكد من توفر المنفذ والشبكة.')
            self.endpoint=ep
            self.sizes=Sizes(ep,self.addr.direct_addresses() if self.mode=='receive' else ())
            if not self.local:keeper=a.create_task(self.keep_sizes())
            self.update(me=short(ep.id()),nat=nat)
            if self.mode=='send':
                await self.serve(ep)
            else:
                await self.receive(ep)
        except Exception as e:
            if not self.stop:
                self.update(phase='Error',ticket='',route='',rtt=None,error=str(e)[:320] or type(e).__name__)
        finally:
            if keeper:
                keeper.cancel()
                await a.gather(keeper,return_exceptions=True)
            if self.sink: self.sink.unlock()
            self.endpoint=None
            if ep: await ep.close()
            if self.stop: self.update(phase='Stopped',ticket='')
    async def keep_sizes(self):
        while True:
            try:await self.sizes.apply(self.conn)
            except (iroh.IrohError,OSError):pass
            await a.sleep(1)
    async def punched(self,c,seconds):
        """Wait for the direct path; after a failure allow split packets too."""
        try:await punch(c,seconds)
        except (NoDirect,EOFError):
            self.sizes.failed=True
            if not self.local:await self.sizes.apply()
            raise
        self.sizes.failed=False
    async def serve(self,ep):
        self.update(phase='Finding IP')
        items=await addresses(ep,self.extra,self.local)
        self.update(phase='Waiting',**invitation(ep,items,self.local))
        self.arrivals=a.Queue()
        greeter=a.create_task(self.greet(ep))
        check_at=0
        try:
            while not self.stop:
                try:c=await a.wait_for(self.arrivals.get(),.35)
                except TimeoutError:
                    if not self.local and not self.extra and time.monotonic()>=check_at:
                        check_at=time.monotonic()+2
                        items=available(ep) or items
                        fresh=invitation(ep,items)
                        if fresh['ticket']!=self.state['ticket']:self.update(**fresh)
                    continue
                if not c: break
                if c.close_reason() is not None:continue
                watch=None
                try:
                    self.conn=c
                    self.update(phase='Punching',error='')
                    # Slightly longer than the receiver, which decides when to retry.
                    await self.punched(c,PUNCH_TIME+3)
                    watch=a.create_task(guard(c))
                    async with a.timeout(12):
                        bi=await c.accept_bi()
                        tx,rx=bi.send(),bi.recv()
                        if await rx.read_exact(1)!=b'N': continue
                    self.modern=c.alpn()==ALPN
                    self.update(modern=self.modern,error='',loss=0)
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
                    self.update(phase='List out',done=0,list_total=len(self.raw),list_done=0)
                    head=b'M'+bytes([self.stripe.width])+packed(len(self.raw))
                    offset=0
                    if self.modern:
                        await a.wait_for(tx.write_all(head+bytes.fromhex(self.plan.key)),45)
                        offset=await a.wait_for(number(rx),90)
                        if offset>len(self.raw):raise EOFError()
                        self.update(list_done=offset)
                    else:
                        await a.wait_for(tx.write_all(head),45)
                    for p in range(offset,len(self.raw),65536):
                        await a.wait_for(tx.write_all(self.raw[p:p+65536]),90)
                    if not self.modern:self.update(phase='Connected')
                    self.pool=Pool(self.stripe,lambda c=c:c.close(3,b'helpers lost'))
                    await self.upload(c,tx,rx)
                    if self.state['phase']=='Complete':
                        self.update(ticket='')
                        return
                except Problem:
                    raise
                except (iroh.IrohError,TimeoutError,EOFError,NoDirect):
                    if self.state['phase']=='Complete':
                        self.update(ticket='')
                        return
                    if self.state['phase']=='Punching':self.update(error='Direct path not opened')
                finally:
                    if watch:watch.cancel()
                    pool,self.pool=self.pool,None
                    if pool:await pool.close()
                    c.close(0,b'end')
                    self.conn=None
                    if self.state['phase']!='Complete':
                        if self.state['phase']=='Remote verify':
                            self.update(error='Final receipt missing')
                        elif self.state['phase']=='Sending':
                            self.update(error='Transfer interrupted')
                        self.update(phase='Waiting',peer='',route='',rtt=None)
        finally:
            greeter.cancel()
            await a.gather(greeter,return_exceptions=True)
    async def greet(self,ep):
        """Accept connections at any time and pass each to its place."""
        tasks=set()
        try:
            while True:
                inc=await ep.accept_next()
                if not inc:
                    self.arrivals.put_nowait(None)
                    return
                if len(tasks)>=16:
                    await inc.refuse()
                    continue
                task=a.create_task(self.sort(inc))
                tasks.add(task);task.add_done_callback(tasks.discard)
        finally:
            for task in tasks:task.cancel()
            await a.gather(*tasks,return_exceptions=True)
    async def sort(self,inc):
        c=None
        try:
            async with a.timeout(12):c=await (await inc.accept()).connect()
            remote=str(c.remote_id())
            if c.alpn()==LANE:
                pool=self.pool
                # Only the peer the sender approved may add connections.
                if not pool or remote!=self.peer or len(pool.conns)>=MOST_HELPERS:raise EOFError()
                await punch(c,PUNCH_TIME)
                if pool is not self.pool or pool.broken:raise EOFError()
                pool.add(c)
                c,kept=None,c
                await guard(kept)
            else:
                if self.arrivals.qsize()>=4:raise EOFError()
                old=self.conn
                # The same peer dialled again, so its earlier connection is dead.
                if old and str(old.remote_id())==remote:old.close(0,b'replaced')
                self.arrivals.put_nowait(c)
                c=None
        except (iroh.IrohError,TimeoutError,EOFError,NoDirect):pass
        finally:
            if c:c.close(0,b'end')
    async def add_helpers(self,box):
        async def one():
            c=None
            try:
                c=await a.wait_for(self.endpoint.connect(self.addr,LANE),CONNECT_TIMEOUT)
                await punch(c,PUNCH_TIME)
                box.add(c)
                c,kept=None,c
                await guard(kept)
            except (iroh.IrohError,TimeoutError,EOFError,NoDirect):pass
            finally:
                if c:c.close(0,b'end')
        await a.gather(*(one() for _ in range(self.helper_count)))
    async def upload(self,c,tx,rx):
        while not self.stop:
            cmd=await a.wait_for(rx.read_exact(1),120)
            if cmd==b'P':
                await tx.write_all(b'P')
            elif self.modern and cmd==b'A':
                offset=await a.wait_for(number(rx),30)
                if offset>len(self.raw):raise EOFError()
                self.update(list_done=offset,**describe(c))
                if offset==len(self.raw):self.update(phase='Connected')
            elif self.modern and cmd==b'K':
                pos=int.from_bytes(await a.wait_for(rx.read_exact(8),30),'big')
                self.update(done=min(pos,self.plan.total),**describe(c))
            elif self.modern and cmd==b'V':
                self.update(phase='Remote verify',done=self.plan.total)
            elif cmd==b'G':
                count=await number(rx)
                if not 1<=count<=(MAX_IDS if self.modern else self.stripe.width): return
                ids=struct.unpack('!%dI'%count,await rx.read_exact(4*count))
                progress=int.from_bytes(await rx.read_exact(8),'big')
                self.update(phase='Sending',done=min(progress,self.plan.total),**describe(c))
                if any(i>=len(self.plan.blocks) for i in ids) or self.stop:return
                if count>self.stripe.width:
                    sizes=[self.plan.blocks[i][2] for i in ids]
                    if max(sizes)>SMALL or sum(sizes)>MAX_BUNDLE:return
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
        previous=(0,0)
        failures=0
        connected=reached=False
        blocked=0
        if not self.local:
            self.update(phase='Finding IP')
            await coordinator(ep)
        while not self.stop:
            c=watch=None
            try:
                self.update(phase='Connecting',error='',route='',rtt=None)
                c=await a.wait_for(ep.connect(self.addr,ALPN),CONNECT_TIMEOUT)
                check(c.alpn()==ALPN,UNREACHABLE)
                self.conn=c
                reached=True
                self.update(phase='Punching')
                await self.punched(c,PUNCH_TIME)
                watch=a.create_task(guard(c))
                connected=True
                blocked=0
                self.modern=True
                self.update(modern=self.modern,loss=0)
                self.update(phase='Awaiting approval',peer=short(c.remote_id()),**describe(c))
                bi=await c.open_bi()
                tx,rx=bi.send(),bi.recv()
                await tx.write_all(b'N')
                while True:
                    tag=await a.wait_for(rx.read_exact(1),25)
                    if tag!=b'W': break
                check(tag==b'M','Request declined or expired')
                self.update(phase='List in',list_total=0,list_done=0)
                self.width=(await a.wait_for(rx.read_exact(1),30))[0]
                check(1<=self.width<=8)
                size=await a.wait_for(number(rx),30)
                check(0<size<=LIMIT)
                # Large manifests must not be forced through a single total
                # deadline on a slow link. Stop only when no bytes arrive.
                if self.modern:
                    key=(await a.wait_for(rx.read_exact(32),30)).hex()
                    if key!=self.list_key or len(self.list_buf)>size:
                        self.list_buf.clear()
                    self.list_key=key
                    await a.wait_for(tx.write_all(packed(len(self.list_buf))),30)
                else:
                    self.list_buf.clear()
                received=self.list_buf
                self.update(list_total=size,list_done=len(received))
                last_mark=len(received)
                last_time=time.monotonic()
                while len(received)<size:
                    part=await a.wait_for(rx.read(min(262144,size-len(received))),90)
                    if not part:raise EOFError('Manifest interrupted')
                    received.extend(part)
                    self.update(list_done=len(received))
                    if self.modern and len(received)<size and (len(received)-last_mark>=131072 or time.monotonic()-last_time>=3):
                        await a.wait_for(tx.write_all(b'A'+packed(len(received))),30)
                        last_mark=len(received)
                        last_time=time.monotonic()
                        self.update(**describe(c))
                if self.modern:
                    await a.wait_for(tx.write_all(b'A'+packed(size)),30)
                self.update(phase='List check')
                raw=bytes(received)
                if self.modern:check(digest(raw)==key,'List changed')
                if not self.sink:
                    plan=await a.to_thread(Plan,raw)
                    self.update(phase='Checking disk',name=plan.label,total=plan.total,files=len(plan.files))
                    self.sink=Sink(self.path,plan)
                    self.update(**await a.to_thread(self.sink.preview))
                else:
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
            except (iroh.IrohError,TimeoutError,EOFError,NoDirect) as e:
                if self.stop: return
                if self.state['phase']=='Punching' or (reached and not connected and c is None):
                    # Each new connection makes both sides probe again at once.
                    blocked+=1
                    if blocked>=(RESUME_ROUNDS if connected else PUNCH_ROUNDS):
                        self.update(route='',rtt=None,ip_paths=0)
                        raise Problem(VARIES if self.state['nat']=='varies' else BLOCKED)
                    self.update(retries=self.state['retries']+1,route='',rtt=None,ip_paths=0)
                    if c: c.close(0,b'retry')
                    await a.sleep(.5)
                    continue
                progress=(self.state['done'],len(self.list_buf))
                if progress>previous:
                    previous=progress
                    failures=0
                    delay=1
                failures+=1
                if not connected or failures>=MAX_FAILURES:
                    self.update(route='',rtt=None,ip_paths=0)
                    raise Problem(UNREACHABLE)
                self.update(phase='Reconnecting',route='',rtt=None,ip_paths=0,retries=self.state['retries']+1,error='Link unavailable. Retrying in %ds.'%delay)
                for _ in range(delay*5):
                    if self.stop: return
                    await a.sleep(.2)
                delay=min(delay*2,15)
            finally:
                if watch:watch.cancel()
                box,self.helpers=self.helpers,None
                if box:await box.close()
                if c: c.close(0,b'end')
                self.conn=None
    async def download(self,c,tx,rx):
        s=self.sink
        missing=[i for i in range(len(s.plan.blocks)) if i not in s.done]
        self.helpers=Collector()
        if self.helper_count and sum(s.plan.blocks[i][2] for i in missing)>WORTH:
            self.helpers.start(self.add_helpers(self.helpers))
        queue=iter(batches(missing,s.plan,self.width,self.modern))
        batch=next(queue,None)
        requested=False
        async def request(group):
            message=b'G'+packed(len(group))+b''.join(map(packed,group))+s.saved.to_bytes(8,'big')
            await a.wait_for(tx.write_all(message),30)
        while batch:
            # Keep at most one additional batch in flight. Consume all outstanding
            # responses in request order before issuing a pause ping.
            while self.paused and not requested and not self.stop:
                self.update(phase='Paused')
                await tx.write_all(b'P')
                await a.wait_for(rx.read_exact(1),15)
                await a.sleep(.6)
            if self.stop: return
            self.update(phase='Receiving',**describe(c))
            if not requested:await request(batch)
            ahead=next(queue,None)
            requested=False
            async def early():
                nonlocal requested
                if not self.stop and not self.paused:
                    await request(ahead)
                    requested=True
                    self.update(early=self.state['early']+1)
            pending=None
            def start_early():
                nonlocal pending
                pending=a.create_task(early())
            self.prefetch=start_early if self.modern and ahead else None
            try:
                await self.stripe.get_group(c,rx,batch,self)
                if pending:await pending
            finally:
                self.prefetch=None
                if pending:
                    if not pending.done():pending.cancel()
                    await a.gather(pending,return_exceptions=True)
            if self.modern and ahead:
                await a.wait_for(tx.write_all(b'K'+s.saved.to_bytes(8,'big')),30)
            batch=ahead
            self.update(**describe(c))
        if self.stop: return
        self.update(phase='Verifying',scanned=0)
        # Once the bytes are local, finishing must not depend on the peer staying up.
        async def keepalive():
            if self.modern:await tx.write_all(b'V')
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
