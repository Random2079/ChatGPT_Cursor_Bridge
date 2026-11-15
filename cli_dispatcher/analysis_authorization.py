"""One analysis-only host grant; never authorizes Cursor or process ARM."""
import hashlib
import threading
import time
from pathlib import Path


class AnalysisAuthorization:
    def __init__(self, preview, *, transport):
        if transport not in ('offline', 'chrome'):
            raise ValueError('Unknown analysis transport')
        self.operation_id = preview['operation_id']
        self.project = str(Path(preview['path']).parent.resolve())
        self.pin = preview['pin']
        self.sha256 = preview['sha256']
        self.snapshot_id = preview['snapshot_id']
        self.snapshot_path = str(Path(preview['path']).resolve())
        self.payload_sha256 = preview['payload_sha256']
        self.request_bytes = preview['payload'].encode('utf-8')
        if (hashlib.sha256(self.request_bytes).hexdigest() != self.payload_sha256
                or hashlib.sha256(preview['raw'].encode('utf-8')).hexdigest() != self.sha256):
            raise RuntimeError('SHA-256 preview не соответствует точным байтам')
        self.transport = transport
        self.revoked = False
        self.deadline = time.monotonic() + 300
        self.sends = 0
        self.lock = threading.RLock()

    def require(self, action, *, project, pin=None, **kwargs):
        with self.lock:
            if self.revoked or time.monotonic() >= self.deadline:
                raise RuntimeError('Разрешение анализа отозвано или истекло')
            if str(Path(project).resolve()) != self.project or (pin is not None and pin != self.pin):
                raise RuntimeError('Разрешение анализа выдано другому снимку или pin')
            if action not in ('status', 'send', 'factory'):
                raise RuntimeError('GPT Analysis не разрешает исполнителя или изменение проекта')
            if action == 'send' and self.sends:
                raise RuntimeError('Одноразовая отправка анализа уже использована')

    def require_payload(self, payload):
        self.require('status', project=self.project, pin=self.pin)
        if (payload.encode('utf-8') != self.request_bytes
                or hashlib.sha256(payload.encode('utf-8')).hexdigest() != self.payload_sha256):
            raise RuntimeError('Точный запрос анализа изменился')

    def require_preview(self, preview):
        self.require_payload(preview['payload'])
        if (preview['operation_id'] != self.operation_id or preview['pin'] != self.pin
                or preview['sha256'] != self.sha256 or preview['snapshot_id'] != self.snapshot_id
                or preview['payload_sha256'] != self.payload_sha256
                or str(Path(preview['path']).resolve()) != self.snapshot_path
                or hashlib.sha256(preview['raw'].encode('utf-8')).hexdigest() != self.sha256):
            raise RuntimeError('Разрешение выдано другому preview или снимку')

    def consume_send(self, *, project, pin):
        with self.lock:
            self.require('send', project=project, pin=pin)
            self.sends += 1

    def revoke(self):
        with self.lock:
            self.revoked = True
        from bridge.host_send_gate import forget_live_grant
        forget_live_grant(self)
