"""Prepare artifacts only. Never install/register/run an extension or native host."""
import argparse
import json
from pathlib import Path
import re
import sys


def prepare(extension_id,pin,output):
    if not re.fullmatch('[a-p]{32}',extension_id):raise ValueError('Invalid extension ID')
    if not re.fullmatch('[0-9a-fA-F-]{36}',pin):raise ValueError('Invalid chat pin')
    output=Path(output).resolve();output.mkdir(parents=True,exist_ok=True)
    config=output/'config.json';host=Path(__file__).with_name('native_host.py').resolve()
    launcher=output/'bridge_native.cmd'
    if any('"' in str(p) or '%' in str(p) or '\n' in str(p) for p in (config,host,launcher,Path(sys.executable))):
        raise ValueError('Unsupported path characters')
    existing = json.loads(config.read_text(encoding='utf-8')) if config.is_file() else {}
    if 'binding_epoch' in existing or (output/'native-channel.json').exists():
        if (existing.get('extension_id'), existing.get('pin'), existing.get('inbox')) != (
                extension_id, pin, str(output/'experimental-inbox.sqlite3')):
            raise ValueError('Production channel must be prepared before generating registration artifacts')
    else:
        config.write_text(json.dumps(dict(extension_id=extension_id,pin=pin,inbox=str(output/'experimental-inbox.sqlite3'))),encoding='utf-8')
    launcher.write_text('@echo off\n"'+sys.executable+'" -I "'+str(host)+'" "'+str(config)+'" %*\n',encoding='utf-8')
    manifest=output/'native-host.json'
    manifest.write_text(json.dumps(dict(name='com.bridge.experimental_handoff',description='Bridge offline experimental capture',
        path=str(launcher),type='stdio',allowed_origins=['chrome-extension://'+extension_id+'/']),indent=2),encoding='utf-8')
    key=r'HKEY_CURRENT_USER\Software\Google\Chrome\NativeMessagingHosts\com.bridge.experimental_handoff'
    (output/'register-host.reg').write_text('Windows Registry Editor Version 5.00\n\n['+key+']\n@='+json.dumps(str(manifest))+'\n',encoding='utf-16')
    return output


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--extension-id',required=True);parser.add_argument('--pin',required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();print(prepare(args.extension_id,args.pin,args.output))
