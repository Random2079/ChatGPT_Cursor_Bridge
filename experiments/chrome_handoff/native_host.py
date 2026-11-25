"""Chrome stdio host: bounded capture only. It cannot arm or call Cursor."""
import json
import os
from pathlib import Path
import struct
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from native_store import NativeStore

MAX_FRAME=128000


def read_message(stream):
    header=stream.read(4)
    if not header:return None
    if len(header)!=4:raise ValueError('short_header')
    size=struct.unpack('<I',header)[0]
    if not 0<size<=MAX_FRAME:raise ValueError('invalid_frame_size')
    data=stream.read(size)
    if len(data)!=size:raise ValueError('short_frame')
    return json.loads(data.decode('utf-8'))


def serve(config,origin,source,target):
    if origin!='chrome-extension://'+config['extension_id']+'/':
        raise ValueError('extension_origin_mismatch')
    store=NativeStore(config['inbox'],config['pin'])
    while True:
        try:
            message=read_message(source)
            if message is None:return
            result=store.receive(message)
        except (ValueError,TypeError,UnicodeError) as error:
            result=dict(ok=False,error=str(error) if str(error).isidentifier() else type(error).__name__)
        data=json.dumps(result,separators=(',',':')).encode('utf-8')
        target.write(struct.pack('<I',len(data))+data);target.flush()
        if not result.get('ok'):return  # Unknown framing/delivery is never retried.


if __name__=='__main__':
    if os.name=='nt':
        import msvcrt
        msvcrt.setmode(sys.stdin.fileno(),os.O_BINARY);msvcrt.setmode(sys.stdout.fileno(),os.O_BINARY)
    config=json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))
    serve(config,sys.argv[2],sys.stdin.buffer,sys.stdout.buffer)
