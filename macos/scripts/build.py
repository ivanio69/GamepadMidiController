#!/usr/bin/env python3
"""Package an offline Apple Silicon app from a framework Python + SDL3.
No compiler, Homebrew, Python installation or network needed on the target Mac.
"""
import argparse
import os
import plistlib
import shutil
import struct
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]
LOADS={0xc,0xd,0x18,0x1f,0x80000018,0x8000001f,0x80000023}

def commands(path):
    data=bytearray(path.read_bytes())
    if len(data)<32 or struct.unpack_from('<I',data)[0]!=0xfeedfacf: return data,[]
    count=struct.unpack_from('<I',data,16)[0];offset=32;result=[]
    for _ in range(count):
        cmd,size=struct.unpack_from('<II',data,offset)
        if cmd in LOADS:
            name_offset=struct.unpack_from('<I',data,offset+8)[0]
            start=offset+name_offset;end=data.index(0,start)
            result.append((start,offset+size,data[start:end].decode(),cmd))
        offset+=size
    return data,result

def dependencies(path):
    return [s for _,_,s,cmd in commands(path)[1] if cmd!=0xd and s.startswith('/opt/homebrew/')]

def relocate(path,replacements):
    data,cmds=commands(path);changed=False
    for start,end,old,cmd in cmds:
        if old in replacements:
            new=replacements[old].encode()+b'\0'
            if len(new)>end-start: raise RuntimeError(f'Load command too short: {path} -> {new}')
            data[start:end]=new+b'\0'*(end-start-len(new));changed=True
    if changed:
        path.chmod(path.stat().st_mode|0o200)
        path.write_bytes(data)
    return bool(cmds)

def minimum_macos(paths):
    required=(14,0,0)
    for path in paths:
        data=path.read_bytes()
        if len(data)<32 or struct.unpack_from('<I',data)[0]!=0xfeedfacf:continue
        offset=32
        for _ in range(struct.unpack_from('<I',data,16)[0]):
            cmd,size=struct.unpack_from('<II',data,offset)
            if cmd in (0x32,0x24):
                value=struct.unpack_from('<I',data,offset+(12 if cmd==0x32 else 8))[0]
                required=max(required,(value>>16,(value>>8)&255,value&255))
            offset+=size
    return '.'.join(map(str,required))

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--output',type=Path,default=ROOT.parent.parent/'outputs')
    parser.add_argument('--sdl',type=Path,default=Path('/opt/homebrew/opt/sdl3/lib/libSDL3.0.dylib'))
    args=parser.parse_args()
    if sys.platform!='darwin' or os.uname().machine!='arm64':
        raise SystemExit('This packager targets Apple Silicon macOS. Run on an arm64 Mac.')
    base=Path(sys.base_prefix)
    if base.name!='3.14' or not (base/'Python').is_file():
        raise SystemExit('Run with a framework build of Python 3.14')
    output=args.output.resolve();output.mkdir(parents=True,exist_ok=True)
    staging=Path(tempfile.mkdtemp(prefix='gamepad-midi-package-'))
    app=staging/'Gamepad MIDI.app'
    contents=app/'Contents';resources=contents/'Resources';frameworks=contents/'Frameworks';macos=contents/'MacOS'
    for p in (resources,frameworks,macos):p.mkdir(parents=True)
    py=frameworks/'Python.framework/Versions/3.14';py.mkdir(parents=True)
    shutil.copy2(base/'Python',py/'Python')
    (py/'Resources').mkdir()
    shutil.copy2(base/'Resources/Info.plist',py/'Resources/Info.plist')

    (py.parent/'Current').symlink_to('3.14')
    (py.parent.parent/'Python').symlink_to('Versions/Current/Python')
    (py.parent.parent/'Resources').symlink_to('Versions/Current/Resources')
    shutil.copytree(base/'lib/python3.14',py/'lib/python3.14',ignore=shutil.ignore_patterns('__pycache__','site-packages','test','tests','idlelib','tkinter','turtledemo','ensurepip','*.pyc'))
    # Ship only the binary extension modules used by this private runtime.
    extensions={'_ctypes','_struct','_json','math','_opcode','_contextvars','_random','_sha2','_blake2','binascii','zlib','_datetime','_bisect','_heapq','_pickle','_queue','array','_posixsubprocess','select','fcntl','unicodedata'}
    for extension in (py/'lib/python3.14/lib-dynload').glob('*.so'):
        if extension.name.split('.')[0] not in extensions: extension.unlink()
    launcher=macos/'GamepadMIDI'
    shutil.copy2(base/'Resources/Python.app/Contents/MacOS/Python',launcher)
    (py/'lib/python3.14/sitecustomize.py').write_text("import sys\nsys.dont_write_bytecode=True\nfrom pathlib import Path\nif len(sys.orig_argv)==1 and Path(sys.executable).name=='GamepadMIDI':\n    sys.path.insert(0,str(Path(sys.executable).resolve().parents[1]/'Resources'))\n    from gamepad_midi.app import main\n    main()\n")
    # Keep pure Python in a ZIP: imports cannot add bytecode to the sealed bundle.
    stdlib=py/'lib/python3.14'
    with zipfile.ZipFile(py/'lib/python314.zip','w',compression=zipfile.ZIP_STORED) as library_zip:
        for source in stdlib.rglob('*'):
            if source.is_file() and 'lib-dynload' not in source.relative_to(stdlib).parts:
                library_zip.write(source,source.relative_to(stdlib))
    for child in list(stdlib.iterdir()):
        if child.name in ('lib-dynload','os.py'):continue
        if child.is_dir():shutil.rmtree(child)
        else:child.unlink()
    shutil.copy2(args.sdl,resources/'libSDL3.0.dylib')
    for filename in ('main.py','ui.html'):
        shutil.copy2(ROOT/'macos'/filename,resources/filename)
    shutil.copytree(ROOT/'macos/gamepad_midi',resources/'gamepad_midi',ignore=shutil.ignore_patterns('__pycache__'))
    shutil.copy2(ROOT/'LICENSE',resources/'LICENSE')
    shutil.copy2(ROOT/'macos/QUICKSTART-RU.txt',resources/'QUICKSTART-RU.txt')
    licenses=resources/'ThirdPartyLicenses';licenses.mkdir()
    shutil.copy2(base/'LICENSE.txt' if (base/'LICENSE.txt').exists() else base/'lib/python3.14/LICENSE.txt',licenses/'Python.txt')
    sdl_license=args.sdl.resolve().parents[1]/'share/licenses/SDL3/LICENSE.txt'
    if sdl_license.exists():shutil.copy2(sdl_license,licenses/'SDL3.txt')
    # Copy runtime dependency closure and rewrite absolute Homebrew links in-place.
    files=[p for p in frameworks.rglob('*') if p.is_file() and not p.is_symlink()]+[resources/'libSDL3.0.dylib',launcher]
    mapping={}
    pending=list(files)
    while pending:
        path=pending.pop()
        for dep in dependencies(path):
            if dep.endswith('/Python'):
                mapping[dep]=py/'Python';continue
            if dep in mapping:continue
            target=frameworks/Path(dep).name
            if not target.exists():shutil.copy2(dep,target);pending.append(target);files.append(target)
            mapping[dep]=target
    for path in files:
        replacements={old:'@loader_path/'+os.path.relpath(target,path.parent) for old,target in mapping.items()}
        macho=relocate(path,replacements)
        if macho:
            subprocess.run(['/usr/bin/codesign','--force','--sign','-',str(path)],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
    info={'CFBundleName':'Gamepad MIDI','CFBundleDisplayName':'Gamepad MIDI','CFBundleIdentifier':'com.ivanio.gamepadmidi.mac',
          'CFBundleVersion':'1','CFBundleShortVersionString':'1.0.0','CFBundleExecutable':'GamepadMIDI',
          'CFBundlePackageType':'APPL','LSMinimumSystemVersion':minimum_macos(files),'NSHighResolutionCapable':True,'LSEnvironment':{'PYTHONNOUSERSITE':'1','PYTHONDONTWRITEBYTECODE':'1'},
          'NSBluetoothAlwaysUsageDescription':'Connect a Bluetooth game controller to send MIDI.',
          'NSHumanReadableCopyright':'Based on GamepadMidiController by Roman Dykyi. GPL-3.0.'}
    (contents/'Info.plist').write_bytes(plistlib.dumps(info))
    for name in ('com.apple.FinderInfo','com.apple.ResourceFork'):
        subprocess.run(['/usr/bin/xattr','-r','-d',name,str(app)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    subprocess.run(['/usr/bin/codesign','--force','--sign','-','--deep',str(app)],check=True,stdout=subprocess.DEVNULL)
    subprocess.run(['/usr/bin/codesign','--verify','--deep','--strict',str(app)],check=True)
    archive=output/'Gamepad-MIDI-macOS-Apple-Silicon.zip'
    if archive.exists():archive.unlink()
    subprocess.run(['/usr/bin/ditto','-c','-k','--sequesterRsrc','--keepParent',str(app),str(archive)],check=True)
    installed=output/'Gamepad MIDI.app'
    if installed.exists():shutil.rmtree(installed)
    shutil.copytree(app,installed,symlinks=True,copy_function=shutil.copy)
    print(installed);print(archive)
    shutil.rmtree(staging)

if __name__=='__main__':main()
