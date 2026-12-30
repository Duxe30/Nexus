"""Several direct connections that share one transfer.

One QUIC connection halves its speed on almost any packet loss, even when the
line has room. A few connections to the same approved peer each back off alone,
so together they keep the upload full. Blocks are cut into chunks and every
connection takes the next chunk when it has room, so a slow one never holds a
fixed share. The main connection stays free for control messages.
"""
import asyncio as a
import struct,time
from collections import deque
import iroh
from storage import check

HELPERS=8
MOST_HELPERS=16
CHUNK=256*1024
WORTH=8*1024*1024         # Smaller transfers finish before helpers are ready.
MOST=4*1024*1024          # Unconfirmed bytes one connection may hold.
EARLY=64*1024*1024        # Bytes kept for groups whose header has not arrived.
HEAD=struct.Struct('!IBI')
LOST=(iroh.IrohError,EOFError,TimeoutError)

class Part:
    def __init__(self,group,lane,offset,data):
        self.group,self.lane,self.offset,self.data=group,lane,offset,data
        self.written=False

class Group:
    def __init__(self,seq,count):
        self.seq,self.left,self.ready=seq,count,a.Event()

class Pool:
    """Sending side."""
    def __init__(self,stripe,lost):
        self.stripe,self.lost=stripe,lost
        self.conns=[]
        self.tasks=set()
        self.queue=deque()
        self.wake=a.Event()
        self.seq=0
        self.broken=False
    def add(self,c):
        self.conns.append(c)
        task=a.create_task(self.work(c))
        self.tasks.add(task);task.add_done_callback(self.tasks.discard)
    def losses(self):
        return sum(c.stats().lost_packets for c in self.conns)
    def room(self,c):
        window=max((p.stats.cwnd for p in c.paths() if p.is_selected),default=0)
        return min(MOST,max(CHUNK,2*window))
    async def confirm(self,stream):
        await stream.stopped()
    async def work(self,c):
        waiting={}
        part=None
        try:
            while True:
                for task in [x for x in waiting if x.done()]:
                    task.result()
                    del waiting[task]
                held=sum(len(p.data) for p in waiting.values())
                if not self.queue or (waiting and held+CHUNK>self.room(c)):
                    wake=a.create_task(self.wake.wait()) if not self.queue else None
                    try:await a.wait([*waiting,*([wake] if wake else [])],timeout=1,return_when=a.FIRST_COMPLETED)
                    finally:
                        if wake:wake.cancel()
                    if c.close_reason() is not None:raise EOFError()
                    continue
                part=self.queue.popleft()
                if not self.queue:self.wake.clear()
                stream=await c.open_uni()
                await stream.write_all(HEAD.pack(part.group.seq,part.lane,part.offset))
                pos=0
                while pos<len(part.data):
                    size=await self.stripe.reserve(len(part.data)-pos)
                    await stream.write_all(bytes(part.data[pos:pos+size]))
                    pos+=size
                await stream.finish()
                waiting[a.create_task(self.confirm(stream))]=part
                if not part.written:
                    part.written=True
                    self.stripe.moved+=len(part.data)
                    part.group.left-=1
                    if not part.group.left:part.group.ready.set()
                part=None
        except LOST:
            # Another connection sends whatever this one did not confirm.
            again=[p for task,p in waiting.items() if not task.done() or task.cancelled() or task.exception()]
            if part:again.append(part)
            if again:
                self.queue.extendleft(reversed(again))
                self.wake.set()
        finally:
            for task in waiting:task.cancel()
            await a.gather(*waiting,return_exceptions=True)
            if c in self.conns:self.conns.remove(c)
            c.close(0,b'end')
            if not self.conns and self.queue:self.fail()
    def fail(self):
        if not self.broken:
            self.broken=True
            self.lost()
    async def send(self,tx,blobs):
        parts=[(i,pos) for i,blob in enumerate(blobs) for pos in range(0,len(blob),CHUNK)]
        group=Group(self.seq,len(parts))
        self.seq+=1
        await tx.write_all(b'H'+struct.pack('!I',group.seq))
        if not parts:return
        self.queue.extend(Part(group,i,pos,memoryview(blobs[i])[pos:pos+CHUNK]) for i,pos in parts)
        self.wake.set()
        while not group.ready.is_set():
            if self.broken or not self.conns:raise EOFError('Helper connections lost')
            try:await a.wait_for(group.ready.wait(),.5)
            except TimeoutError:pass
    async def close(self):
        self.broken=True
        tasks=list(self.tasks)
        for task in tasks:task.cancel()
        await a.gather(*tasks,return_exceptions=True)

class Collector:
    """Receiving side."""
    def __init__(self):
        self.conns=[]
        self.tasks=set()
        self.next=0
        self.sizes=None
        self.early={}
        self.early_bytes=0
        self.changed=a.Event()
    def start(self,work):
        task=a.create_task(work)
        self.tasks.add(task);task.add_done_callback(self.tasks.discard)
        return task
    def add(self,c):
        self.conns.append(c)
        self.start(self.listen(c))
    def losses(self):
        return sum(c.stats().lost_packets for c in self.conns)
    async def listen(self,c):
        slots=a.Semaphore(32)
        try:
            while True:
                await slots.acquire()
                stream=await c.accept_uni()
                self.start(self.read(c,stream,slots))
        except LOST:pass
        finally:
            if c in self.conns:self.conns.remove(c)
    async def read(self,c,stream,slots):
        try:
            seq,lane,offset=HEAD.unpack(await stream.read_exact(HEAD.size))
            data=await stream.read_to_end(CHUNK)
            if seq<self.next:return                 # Sent twice after a lost connection.
            if seq==self.next and self.sizes is not None:self.place(lane,offset,data)
            else:
                check(self.early_bytes+len(data)<=EARLY,'Too much early data')
                self.early.setdefault(seq,[]).append((lane,offset,data))
                self.early_bytes+=len(data)
        except LOST:pass
        except Exception:c.close(4,b'bad chunk')
        finally:slots.release()
    def place(self,lane,offset,data):
        check(lane<len(self.sizes) and offset%CHUNK==0 and len(data)==min(CHUNK,self.sizes[lane]-offset)>0,'Bad chunk')
        if offset in self.seen[lane]:return
        self.seen[lane].add(offset)
        self.buffers[lane][offset:offset+len(data)]=data
        self.left[lane]-=len(data)
        self.arrived(len(data))
        if not self.left[lane]:self.full.append(lane)
        self.changed.set()
    async def group(self,main,seq,sizes,arrived,idle):
        """Yield (lane, bytes) as each lane becomes complete."""
        check(seq==self.next,'Unexpected group')
        self.seen=[set() for _ in sizes]
        self.buffers=[bytearray(n) for n in sizes]
        self.left=list(sizes)
        self.full=deque(i for i,n in enumerate(sizes) if not n)
        self.arrived=arrived
        self.sizes=sizes
        try:
            for lane,offset,data in self.early.pop(seq,()):
                self.early_bytes-=len(data)
                self.place(lane,offset,data)
            for _ in sizes:
                quiet=time.monotonic()
                while not self.full:
                    self.changed.clear()
                    try:
                        await a.wait_for(self.changed.wait(),1)
                        quiet=time.monotonic()
                    except TimeoutError:
                        # Chunks arrive elsewhere, so nothing else reports a lost session here.
                        if main.close_reason() is not None or time.monotonic()-quiet>idle:raise EOFError('No data')
                lane=self.full.popleft()
                data,self.buffers[lane]=bytes(self.buffers[lane]),None
                yield lane,data
        finally:
            self.sizes=None
            self.next=seq+1
    async def close(self):
        for c in list(self.conns):c.close(0,b'end')
        tasks=list(self.tasks)
        for task in tasks:task.cancel()
        await a.gather(*tasks,return_exceptions=True)
