"""Build the installer from package/ with the C# compiler included in Windows."""
import hashlib,os,subprocess,sys,tempfile,zipfile
from pathlib import Path
src=Path(__file__).resolve().parent/'installer'
package=Path(sys.argv[1] if len(sys.argv)>1 else 'package').resolve()
out=Path('NEXUS-1.4.2-Direct-beta-Windows-x64.exe').resolve()
csc=Path(os.environ['WINDIR'])/'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
base=[str(csc),'/nologo','/target:winexe','/platform:x64','/optimize','/codepage:65001',
      '/win32icon:'+str(package/'Nexus.ico'),'/win32manifest:'+str(src/'app.manifest'),
      '/r:System.IO.Compression.dll','/r:System.IO.Compression.FileSystem.dll','/r:Microsoft.CSharp.dll']
with tempfile.TemporaryDirectory() as d:
    payload=Path(d)/'payload.zip';remove=Path(d)/'Uninstall.exe'
    with zipfile.ZipFile(payload,'w',zipfile.ZIP_DEFLATED) as z:
        for p in sorted(package.rglob('*')):
            if p.is_file() and '__pycache__' not in p.parts:z.write(p,p.relative_to(package).as_posix())
    subprocess.run(base+['/out:'+str(remove),str(src/'Uninstall.cs'),str(src/'Common.cs')],check=True)
    subprocess.run(base+['/out:'+str(out),'/resource:'+str(payload)+',payload','/resource:'+str(remove)+',uninstall',
                         str(src/'Setup.cs'),str(src/'Common.cs')],check=True)
print(out.name,round(out.stat().st_size/1e6,1),'MB SHA256',hashlib.sha256(out.read_bytes()).hexdigest())
