"""Chrome stdio host: bounded capture and relay for the Bridge return owner."""
import json
import os
from pathlib import Path
import struct
import sys
import time
from tempfile import NamedTemporaryFile
from uuid import UUID, uuid4

sys.path.insert(0,str(Path(__file__).resolve().parent))
from native_store import NativeStore
from return_wire import MAX_FRAME, RETURN_KINDS, relay


def read_message(stream):
    header=stream.read(4)
    if not header:return None
    if len(header)!=4:raise ValueError('short_header')
    size=struct.unpack('<I',header)[0]
    if not 0<size<=MAX_FRAME:raise ValueError('invalid_frame_size')
    data=stream.read(size)
    if len(data)!=size:raise ValueError('short_frame')
    return json.loads(data.decode('utf-8'))


def rebind(config, config_path, store, message):
    pin = message.get('chat_id')
    try:
        valid = isinstance(pin, str) and str(UUID(pin)) == pin
    except ValueError:
        valid = False
    if set(message) != {'kind', 'chat_id'} or not valid:
        raise ValueError('invalid_pin')
    if config_path is None:
        raise ValueError('rebind_unavailable')
    path = Path(config_path)
    with store.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        if db.execute("SELECT 1 FROM events WHERE state IN ('pending','uncertain') LIMIT 1").fetchone():
            raise ValueError('pending_or_uncertain')
        current = json.loads(path.read_text(encoding='utf-8'))
        if current != config:
            raise ValueError('binding_changed')
        store.archive_events(db, int(time.time()*1000))
        updated = dict(config, pin=pin, binding_id=uuid4().hex)
        tmp = None
        try:
            with NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False) as output:
                tmp = Path(output.name)
                json.dump(updated, output)
            db.execute('DELETE FROM source WHERE id=1')
            tmp.replace(path)
        finally:
            if tmp is not None:
                tmp.unlink(missing_ok=True)
    return updated


def serve(config,origin,source,target,config_path=None):
    if origin!='chrome-extension://'+config['extension_id']+'/':
        raise ValueError('extension_origin_mismatch')
    store=NativeStore(config['inbox'],config['pin'])
    while True:
        try:
            message=read_message(source)
            if message is None:return
            if isinstance(message, dict) and message.get('kind') == 'rebind':
                config = rebind(config, config_path, store, message)
                store.pin = config['pin']
                result = dict(ok=True, pin=store.pin)
            elif isinstance(message, dict) and isinstance(message.get('kind'), str) and message['kind'] in RETURN_KINDS:
                result = relay(config_path, message) if config_path is not None else dict(ok=False, error='return_unavailable')
            else:
                result=store.receive(message)
                if message.get('kind') == 'hello' and config.get('binding_id'):
                    result['binding_id'] = config['binding_id']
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
    serve(config,sys.argv[2],sys.stdin.buffer,sys.stdout.buffer,sys.argv[1])
