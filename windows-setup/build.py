from pathlib import Path, PureWindowsPath
from shutil import copy2,copytree
import hashlib
src=Path('next')
dest=Path('package')
licenses=src/'licenses'
base=Path('Nexus')
copytree(base/'licenses',licenses,dirs_exist_ok=True)
copy2(base/'runtime/LICENSE.txt',licenses/'Python.txt')
for t in ['MIT','APACHE']:
    copy2(base/('runtime/iroh-2.0.0.dist-info/licenses/LICENSE-'+t),licenses/('iroh-'+t+'.txt'))
copy2(base/'runtime/blake3-1.0.12.dist-info/licenses/LICENSE',licenses/'blake3.txt')
def checksum(root):
    out=root/'SHA256SUMS.txt'
    def collect():
        for p in sorted(root.rglob('*')):
            if p.is_file() and p!=out and '__pycache__' not in p.parts:
                yield hashlib.sha256(p.read_bytes()).hexdigest()+'  '+p.relative_to(root).as_posix()+'\n'
    out.write_text(''.join(collect()))
checksum(src)
copytree(base/'runtime',dest/'runtime',dirs_exist_ok=True)
copy2(base/'Nexus.exe',dest)
copytree(licenses,dest/'licenses',dirs_exist_ok=True)
for pattern in ['*.py','*.c','*.rc','*.ico','COPYRIGHT.md','THIRD_PARTY.md','requirements.txt','packaging/windows/*.cmd','docs/*.txt']:
    for p in src.glob(pattern):copy2(p,dest)
checksum(dest)
with open('remove.nsh','w') as out:
    for p in sorted(dest.rglob('*'),reverse=True):
        item=str(PureWindowsPath(p.relative_to(dest)))
        assert not any(char in item for char in '"$*?')
        out.write(('Delete' if p.is_file() else 'RMDir')+' "$INSTDIR\\'+item+'"\n')
