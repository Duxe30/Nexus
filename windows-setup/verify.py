import hashlib,zlib,struct,subprocess
from pathlib import Path
path=Path('NEXUS-1.4.2-Direct-beta-Windows-x64.exe')
s=path.read_bytes()
assert s[:2]==b'MZ'
off=struct.unpack_from('<I',s,60)[0]
assert s[off:off+6]==b'PE\x00\x00\x64\x86'
assert zlib.crc32(s[512:-4])==int.from_bytes(s[-4:],'little')
print('PASS PE x64 NSIS CRC')
subprocess.run(['builder/usr/lib/7zip/7z','x',str(path),'-overify','-y'],check=True,stdout=subprocess.DEVNULL)
count=0
for p in Path('package').rglob('*'):
    if not p.is_file():continue
    q=Path('verify')/p.relative_to('package')
    assert q.is_file() and q.read_bytes()==p.read_bytes(),p
    count+=1
print('PASS all',count,'payload files byte-identical, including launcher and runtime')
print('Installer SHA256',hashlib.sha256(s).hexdigest())
