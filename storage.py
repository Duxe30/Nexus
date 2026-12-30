"""Nexus storage. All positions are derived from a validated manifest."""
import os, re, json, stat, shutil, itertools
from pathlib import Path, PureWindowsPath
from blake3 import blake3

BLOCK = 4 * 1024**2
LIMIT = 48 * 1024**2
MAX_FILES = 100000
MAX_BLOCKS = 525000

class Problem(Exception):
    pass

class Repairable(Problem):
    pass

def check(ok, msg='Invalid transfer description'):
    if not ok:
        raise Problem(msg)

# Identical full zero blocks have one fixed digest. Compare every byte;
# this also covers sparse ranges without trusting filesystem metadata.
_ZERO=bytes(BLOCK)
_ZERO_DIGEST=blake3(_ZERO).hexdigest()
def digest(data):
    if len(data)==BLOCK and data==_ZERO: return _ZERO_DIGEST
    return blake3(data).hexdigest()

def validate_volume(fs,largest):
    if fs.upper() in ('FAT','FAT32') and largest>=2**32:
        raise Problem('FAT32 file size limit')

def volume_type(folder):
    if os.name!='nt': return ''
    import ctypes as ct
    win=ct.WinDLL('kernel32',use_last_error=True)
    root=ct.create_unicode_buffer(32768)
    name=ct.create_unicode_buffer(256)
    if not win.GetVolumePathNameW(str(folder),root,len(root)):
        raise ct.WinError(ct.get_last_error())
    if not win.GetVolumeInformationW(root.value,None,0,None,None,None,name,len(name)):
        raise ct.WinError(ct.get_last_error())
    return name.value

def capacity(folder,plan,existing):
    fs=volume_type(folder)
    validate_volume(fs,max(n for _,n in plan.files))
    free=shutil.disk_usage(folder).free
    if not existing: check(free>=plan.total,'Insufficient free space. Free space and resume.')
    return free,fs


def encode(x):
    return json.dumps(x, separators=(',', ':'), ensure_ascii=False).encode()

def name(s):
    check(type(s) is str and 0 < len(s) <= 200 and s[-1] not in '. '
          and not re.search(r'[<>:"/\\|?*\x00-\x1f\u202a-\u202e\u2066-\u2069]',s)
          and not PureWindowsPath(s).is_reserved()
          and s.split('.')[0].strip().upper() not in ('CONIN$','CONOUT$','CLOCK$'),
          'Unsupported or unsafe Windows filename')
    return s

def safe(p):
    if os.path.lexists(p):
        s = p.lstat()
        check(not stat.S_ISLNK(s.st_mode) and not getattr(s,'st_file_attributes',0) & 1024,
              'Links and junctions are not supported')
        check(stat.S_ISDIR(s.st_mode) or (stat.S_ISREG(s.st_mode) and s.st_nlink==1),
              'Only plain files and folders are supported')

def paths(root):
    safe(root)
    if root.is_file():
        yield root
    else:
        def fail(exc):
            raise exc
        for base,dirs,files in os.walk(root,onerror=fail):
            dirs.sort()
            for d in dirs:
                safe(Path(base)/d)
            for f in sorted(files):
                p=Path(base)/f
                safe(p)
                yield p

def scan(root, report, on_size=None):
    check(root.exists() and root.name, 'Choose an existing file or folder')
    entries=[]
    total=0
    count=0
    items=[]
    for p in paths(root):
        st=p.stat()
        items.append((p,st.st_size,st.st_mtime_ns))
        check(len(items)<=MAX_FILES,'Too many files')
        if len(items)%128==0: report(0)
    check(sum((n+BLOCK-1)//BLOCK for _,n,_ in items)<=MAX_BLOCKS,'Too many blocks')
    if on_size: on_size(sum(n for _,n,_ in items),len(items))
    for p,size,stamp in items:
        rel=p.relative_to(root.parent).as_posix()
        for part in rel.split('/'):
            name(part)
        if len(entries)%128==0: report(total)
        safe(p)
        hashes=[]
        with p.open('rb') as f:
            while data:=f.read(BLOCK):
                total+=len(data)
                count+=1
                check(count<=MAX_BLOCKS,'Too many blocks')
                report(total)
                hashes.append(digest(data))
            check(f.tell()==size and p.stat().st_mtime_ns==stamp,'Source changed. Share again.')
        entries.append([rel,size,hashes])
        check(len(entries)<=MAX_FILES,'Too many files')
    check(entries,'The selected folder has no files')
    raw=encode(entries)
    check(len(raw)<=LIMIT,'File list is too large')
    return raw

class Plan:
    def __init__(self,raw):
        self.key=digest(raw)
        self.files=[]
        self.blocks=[]
        self.total=0
        seen=set()
        dirs=set()
        entries=json.loads(raw)
        check(type(entries) is list and 0<len(entries)<=MAX_FILES)
        for rel,size,hashes in entries:
            check(type(rel) is str and len(rel)<=1024)
            parts=rel.split('/')
            check(len(parts)<=64)
            for part in parts:
                name(part)
            if not self.files:
                self.label=parts[0]
            check(parts[0]==self.label)
            key=rel.casefold()
            check(key not in seen and key not in dirs)
            seen.add(key)
            for n in range(1,len(parts)):
                d='/'.join(parts[:n]).casefold()
                check(d not in seen)
                dirs.add(d)
            check(type(size) is int and size>=0 and type(hashes) is list
                  and len(hashes)==(size+BLOCK-1)//BLOCK)
            self.total+=size
            self.files.append((rel,size))
            check(len(self.blocks)+len(hashes)<=MAX_BLOCKS)
            for j,h in enumerate(hashes):
                check(type(h) is str and re.fullmatch('[a-f0-9]{64}',h))
                off=j*BLOCK
                self.blocks.append((rel,off,min(BLOCK,size-off),h))

    def source(self,base,i):
        rel,off,n,h=self.blocks[i]
        p=base/rel
        safe(p)
        with p.open('rb') as f:
            f.seek(off)
            data=f.read(n)
        check(len(data)==n and digest(data)==h,'Source changed. Stop and share again.')
        return data

class Sink:
    def __init__(self,folder,plan):
        self.plan=plan
        check(folder.is_dir(),'Choose an existing destination folder')
        self.folder=folder.resolve()
        self.stage=self.folder/('.nexus-'+plan.key+'.part')
        self.final=self.folder/plan.label
        self.handle=None
        self.done=set()
        self.saved=0

    def preview(self):
        existing=os.path.lexists(self.stage)
        check(not os.path.lexists(self.final),'Destination already exists. Choose another folder.')
        free,fs=capacity(self.folder,self.plan,existing)
        return dict(free=free,fs=fs,partial=existing)
    def lock(self):
        if self.handle: return
        lock=self.folder/('.nexus-'+self.plan.key+'.lock')
        safe(lock)
        handle=lock.open('a+b')
        try:
            if os.name=='nt':
                import msvcrt
                handle.seek(0)
                msvcrt.locking(handle.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError:
            handle.close()
            raise Problem('This destination is already receiving the transfer.')
        self.handle=handle

    def unlock(self):
        if self.handle:
            self.handle.close()
            self.handle=None

    def prepare(self,report):
        self.lock()
        self.preview()
        check(not os.path.lexists(self.final),'Destination already exists. Choose another folder.')
        safe(self.stage)
        self.stage.mkdir(exist_ok=True)
        allowed={r for r,_ in self.plan.files}
        for p in paths(self.stage):
            check(p.relative_to(self.stage).as_posix() in allowed,'Unexpected file in staging folder')
        for seq,(rel,size) in enumerate(self.plan.files):
            if seq%128==0: report(0)
            p=self.stage/rel
            for d in reversed(p.relative_to(self.stage).parents):
                parent=self.stage/d
                safe(parent)
                parent.mkdir(exist_ok=True)
            safe(p)
            if not p.exists():
                p.touch(exist_ok=False)
            check(p.is_file() and p.stat().st_size<=size,'Unexpected partial file size')
        self.verify(report,False)
        check(shutil.disk_usage(self.folder).free>=self.plan.total-self.saved,
              'Insufficient free space. Free space and resume.')

    def verify(self,report,final):
        done=set()
        saved=0
        checked=0
        # Keep a single file handle during sequential scans. Do not repeatedly
        # open a 300 GiB file tens of thousands of times.
        for rel,group in itertools.groupby(enumerate(self.plan.blocks),key=lambda x:x[1][0]):
            p=self.stage/rel
            safe(p)
            with p.open('rb') as f:
                available=os.fstat(f.fileno()).st_size
                for i,(_,off,n,h) in group:
                    if available>=off+n:
                        if digest(f.read(n))==h:
                            done.add(i)
                            saved+=n
                    checked+=n
                    report(checked)
        self.done,self.saved=done,saved
        if final:
            if len(done)!=len(self.plan.blocks):
                raise Repairable('Verification failed. Resume to repair.')
            # Reject extra files (including unexpected zero-length files) added after preparation.
            expected={r for r,_ in self.plan.files}
            actual={p.relative_to(self.stage).as_posix() for p in paths(self.stage)}
            check(actual==expected,'Contents of staging folder changed during transfer')
            for rel,size in self.plan.files:
                check((self.stage/rel).stat().st_size==size,'Unexpected size')
            report(checked)
            check(not os.path.lexists(self.final),'Target already exists')
            (self.stage/self.plan.label).rename(self.final)
            try:
                self.stage.rmdir()
                self.unlock()
                (self.folder/('.nexus-'+self.plan.key+'.lock')).unlink(missing_ok=True)
            except OSError:
                pass

    def store(self,i,data):
        rel,off,n,h=self.plan.blocks[i]
        check(len(data)==n and digest(data)==h,'Damaged block. Resume to retry.')
        p=self.stage/rel
        safe(p)
        with p.open('r+b') as f:
            f.seek(off)
            check(f.write(data)==n,'Short disk write')
            f.flush()
            os.fsync(f.fileno())
        self.done.add(i)
        self.saved+=n
