"""List probes by default. Explicit local SWD write after H signoff only."""
import argparse, shutil, subprocess, tempfile, struct, re, hashlib
from pathlib import Path

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--board',choices=['RevA-01','RevA-02'])
    p.add_argument('--serial')
    p.add_argument('--bin',type=Path)
    p.add_argument('--approved-sha256')
    args=p.parse_args()
    if not any(vars(args).values()):
        for cmd in [['system_profiler','SPUSBDataType'],['dfu-util','-l']]:
            if shutil.which(cmd[0]): subprocess.run(cmd,check=False)
            else: print(cmd[0], 'unavailable')
        print('J-Link:',shutil.which('JLinkExe') or 'unavailable')
        return
    if not (args.board and args.bin and args.approved_sha256 and re.fullmatch('[0-9]+',args.serial or '')):
        p.error('Specify board, J-Link serial, binary and approved SHA256 together')
    data=args.bin.read_bytes()
    if not 512<=len(data)<=262144 or hashlib.sha256(data).hexdigest()!=args.approved_sha256:
        p.error('size or digest mismatch')
    sp,pc=struct.unpack_from('<II',data)
    if sp!=0x20018000 or not pc&1 or not 0x8000200<=pc<0x8000000+len(data):
        p.error('unexpected vectors')
    if not shutil.which('JLinkExe'): p.error('Install SEGGER J-Link and verify GD32F305RC support')
    key=args.board+'@'+args.serial
    if input('Confirm H approval, exclusive board and probe wiring by typing '+key+' > ')!=key:
        p.error('cancelled')
    with tempfile.TemporaryDirectory() as d:
        Path(d,'image.bin').write_bytes(data)
        Path(d,'run.jlink').write_text('r\nh\nloadbin image.bin, 0x08000000\nverifybin image.bin, 0x08000000\nr\ng\nexit\n')
        subprocess.run(['JLinkExe','-SelectEmuBySN',args.serial,'-device','GD32F305RC',
                        '-if','SWD','-speed','1000','-AutoConnect','1','-ExitOnError','1',
                        '-CommanderScript','run.jlink'],cwd=d,check=True)
if __name__=='__main__':
    main()
