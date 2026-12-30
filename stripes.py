"""Bounded parallel QUIC lanes with optional small-file coalescing. Optional systematic single-erasure XOR code."""
import asyncio as a
import time
import iroh
from storage import check, digest

def parity(chunks,n):
    x=0
    for data in chunks:
        x ^= int.from_bytes(data,'little')
    return x.to_bytes(n,'little')

SMALL = 256 * 1024
MAX_BUNDLE = 4 * 1024 * 1024
MAX_IDS = 128

def batches(missing,plan,width,modern):
    start=0
    while start<len(missing):
        count=width
        if modern and plan.blocks[missing[start]][2]<=SMALL:
            size=take=0
            for i in missing[start:start+MAX_IDS]:
                n=plan.blocks[i][2]
                if n>SMALL or size+n>MAX_BUNDLE:break
                size+=n
                take+=1
            # Never group tiny files with a large file just to fill a request.
            count=take
        yield missing[start:start+count]
        start+=count

def split_lanes(ids,width):
    return [ids[i::width] for i in range(min(width,len(ids)))]

def pieces(plan,ids,data):
    pos=0
    for block in ids:
        size=plan.blocks[block][2]
        yield block,data[pos:pos+size]
        pos+=size

class Stripe:
    def __init__(self):
        self.fec='auto'
        self.width=4
        self._limit=0.0
        self._changed=a.Event()
        self.next_write=0
        self.loss_window=None
        self.idle_timeout=90
        self.moved=0
        self.parity_bytes=0
        self.data_lanes=0

    def choose(self,c,count):
        ss=c.stats()
        sent,lost=ss.udp_tx_datagrams,ss.lost_packets
        old=self.loss_window
        if not old or old[0]!=c.stable_id():
            old=(c.stable_id(),0,0,False)
        active=old[3]
        if sent-old[1]>=100:
            rate=(lost-old[2])/max(1,sent-old[1])
            active=rate>=(.005 if active else .015)
            self.loss_window=(c.stable_id(),sent,lost,active)
        return count>=2 and (self.fec=='on' or (self.fec=='auto' and active))

    @property
    def limit(self):
        return self._limit

    @limit.setter
    def limit(self,value):
        if self._limit!=value:
            self._limit=value
            self.next_write=0
            self._changed.set()
            self._changed=a.Event()

    async def reserve(self,remaining):
        # One clock for every payload and parity lane in this session.
        while self.limit:
            rate=self.limit*1_000_000
            size=min(remaining,524288,max(512,int(rate*.02)))
            signal=self._changed
            now=time.monotonic()
            self.next_write=max(now,self.next_write)+size/rate
            try:
                await a.wait_for(signal.wait(),self.next_write-now)
            except TimeoutError:
                if signal is self._changed:
                    return size
            # Rebook any unsent bytes using the newly applied limit.
        return min(remaining,524288)

    async def push(self,stream,index,data):
        try:
            pos=0
            while pos<len(data):
                size=await self.reserve(len(data)-pos)
                await stream.write_all(data[pos:pos+size])
                pos+=size
                self.moved+=size
                if index>=self.data_lanes:self.parity_bytes+=size
            await stream.finish()
        except iroh.IrohError:
            # Receiver may stop a redundant stream once enough blocks are present.
            return

    async def send_group(self,c,tx,ids,session):
        groups=split_lanes(ids,self.width)
        self.data_lanes=len(groups)
        def gather_files():
            return [b''.join(session.plan.source(session.path.parent,i) for i in lane) for lane in groups]
        blocks=await a.to_thread(gather_files)
        pool=session.pool
        if pool and pool.conns and self.fec!='on':
            session.update(lanes=len(pool.conns),fec_active=False,loss=pool.losses())
            await pool.send(tx,blocks)
            session.update(traffic=session.state['traffic']+sum(map(len,blocks)),blocks=session.state['blocks']+len(ids))
            return
        extra=self.choose(c,len(blocks))
        if extra:
            blocks.append(await a.to_thread(parity,blocks,max(map(len,blocks))))
        await tx.write_all(b'E' if extra else b'D')
        streams=[]
        for i in range(len(blocks)):
            lane=await c.open_uni()
            await lane.write_all(bytes([i]))
            streams.append(lane)
        session.update(lanes=len(blocks),fec_active=extra,loss=c.stats().lost_packets)
        await a.gather(*(self.push(st,i,blocks[i]) for i,st in enumerate(streams)))
        session.update(traffic=session.state['traffic']+sum(map(len,blocks[:len(groups)])),
                       redundancy=self.parity_bytes,
                       blocks=session.state['blocks']+len(ids))

    async def get_group(self,c,rx,ids,session):
        tag=await a.wait_for(rx.read_exact(1),180)
        check(tag in (b'D',b'E',b'H'),'Source changed. Request a new invitation.')
        extra=tag==b'E'
        groups=split_lanes(ids,session.width)
        k=len(groups)
        plan=session.sink.plan
        sizes=[sum(plan.blocks[i][2] for i in group) for group in groups]
        threshold=(sum(sizes)+1)//2
        arrived=0
        if tag==b'H':
            await self.get_shared(c,rx,groups,sizes,threshold,session)
            return
        if extra: sizes.append(max(sizes))
        session.update(lanes=len(sizes),fec_active=extra,loss=c.stats().lost_packets)
        lanes={}
        async def pull(lane,index):
            nonlocal arrived
            try:
                # This timeout measures inactivity, not total transfer time.
                buf=bytearray()
                while len(buf)<sizes[index]:
                    part=await a.wait_for(lane.read(min(262144,sizes[index]-len(buf))),self.idle_timeout)
                    if not part: return index,None
                    buf.extend(part)
                    self.moved+=len(part)
                    if index<k:
                        arrived+=len(part)
                        if arrived>=threshold and session.prefetch:
                            request,session.prefetch=session.prefetch,None
                            request()
                    else:
                        self.parity_bytes+=len(part)
                        session.update(redundancy=self.parity_bytes)
                data=bytes(buf)
                if index<k and any(digest(piece)!=plan.blocks[i][3] for i,piece in pieces(plan,groups[index],data)):
                    return index,None
                return index,data
            except (iroh.IrohError,EOFError,TimeoutError):
                return index,None
        async def commit(index,data,repaired=False):
            # Mark a block complete only after integrity check, write and fsync.
            def write_lane():
                for i,piece in pieces(plan,groups[index],data):
                    check(not session.stop,'Stopped')
                    session.sink.store(i,piece)
            await a.to_thread(write_lane)
            session.update(done=session.sink.saved,blocks=session.state['blocks']+len(groups[index]),
                           traffic=session.state['traffic']+(0 if repaired else len(data)))
        tasks=[]
        good={}
        try:
            for _ in sizes:
                lane=await a.wait_for(c.accept_uni(),30)
                i=(await a.wait_for(lane.read_exact(1),30))[0]
                check(i<len(sizes) and i not in lanes,'Unexpected stream ID')
                lanes[i]=lane
                tasks.append(a.create_task(pull(lane,i)))
            for task in a.as_completed(tasks):
                i,data=await task
                if data is not None:
                    if i<k: await commit(i,data)
                    good[i]=data
                if len(good)==k: break
            if len(good)<k: raise EOFError('Too many missing lanes')
        finally:
            for task in tasks:
                if not task.done(): task.cancel()
            await a.gather(*tasks,return_exceptions=True)
            for i,lane in lanes.items():
                if i not in good:
                    try: await lane.stop(0)
                    except iroh.IrohError: pass
        if k in good:
            missing=next(i for i in range(k) if i not in good)
            restored=(await a.to_thread(parity,good.values(),sizes[k]))[:sizes[missing]]
            await commit(missing,restored,True)
            session.update(recovered=session.state['recovered']+1)

    async def get_shared(self,c,rx,groups,sizes,threshold,session):
        """Receive one group over the helper connections."""
        plan=session.sink.plan
        total=0
        def arrived(n):
            nonlocal total
            total+=n
            self.moved+=n
            if total>=threshold and session.prefetch:
                request,session.prefetch=session.prefetch,None
                request()
        seq=int.from_bytes(await a.wait_for(rx.read_exact(4),30),'big')
        helpers=session.helpers
        session.update(lanes=len(helpers.conns),fec_active=False,loss=helpers.losses())
        async for index,data in helpers.group(c,seq,sizes,arrived,self.idle_timeout):
            def store():
                ready=list(pieces(plan,groups[index],data))
                if any(digest(piece)!=plan.blocks[i][3] for i,piece in ready):return False
                for i,piece in ready:
                    check(not session.stop,'Stopped')
                    session.sink.store(i,piece)
                return True
            if not await a.to_thread(store):raise EOFError('Damaged block')
            session.update(done=session.sink.saved,blocks=session.state['blocks']+len(groups[index]),
                           traffic=session.state['traffic']+len(data))
