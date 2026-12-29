"""Local relay for GPT returns. The native host only forwards requests."""
import http.client
import json
import re
import time
from pathlib import Path

MAX_FRAME = 128_000
RETURN_KINDS = frozenset(('return_poll', 'return_prepare', 'return_fail', 'return_commit', 'return_ack', 'return_trace',
                          'return_probe', 'return_chunk'))
RETURN_PATH = '/gpt-return/v1'
AUTH_HEADER = 'X-Bridge-Return-Key'


def encode_return_frame(value):
    """Serialize one return frame as UTF-8 JSON without ASCII escaping."""
    try:
        return json.dumps(value, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    except (TypeError, ValueError) as exc:
        raise ValueError('return_frame_unserializable') from exc


def endpoint_path(config_path):
    return Path(config_path).with_name('return-endpoint.json')


def relay(config_path, message):
    connection = None
    try:
        endpoint = json.loads(endpoint_path(config_path).read_text(encoding='utf-8'))
        port, key = endpoint['port'], endpoint['key']
        if type(port) is not int or not 1 <= port <= 65535 or not re.fullmatch(r'[0-9a-f]{64}', key):
            raise ValueError('invalid_endpoint')
        connection = http.client.HTTPConnection('127.0.0.1', port, timeout=6)
        connection.request('POST', RETURN_PATH, body=encode_return_frame(message),
                           headers={AUTH_HEADER: key, 'Content-Type': 'application/json'})
        response = connection.getresponse()
        if response.status != 200:
            raise ValueError('relay_refused')
        data = response.read(MAX_FRAME + 1)
        if len(data) > MAX_FRAME:
            raise ValueError('response_too_large')
        result = json.loads(data)
        if not isinstance(result, dict):
            raise ValueError('invalid_response')
        trace = result.get('commit_trace_ms')
        if message.get('kind') == 'return_commit' and result.get('committed') and isinstance(trace, dict):
            trace['native_http_received'] = time.time_ns() // 1_000_000
        return result
    except (OSError, ValueError, TypeError, KeyError, http.client.HTTPException):
        # A lost commit response may already have consumed the permission.
        return dict(ok=False, error='return_connection_lost')
    finally:
        if connection is not None:
            connection.close()
