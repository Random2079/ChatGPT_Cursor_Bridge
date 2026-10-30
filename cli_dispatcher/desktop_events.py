"""Durable UI facts, separate from authoritative runner/send persistence."""
import json
import threading
from datetime import datetime, timezone
from pathlib import Path


class DesktopEvents:
    def __init__(self, path: Path):
        self.path = path
        self.lock = threading.RLock()
        self.rows = []
        if path.exists():
            for line in path.read_text(encoding='utf-8').splitlines():
                try:
                    self.rows.append(json.loads(line))
                except ValueError:
                    raise RuntimeError('Повреждён журнал событий; запуск запрещён')

    def append(self, operation_id, kind, summary, **details):
        with self.lock:
            row = dict(protocol_version=1, seq=len(self.rows)+1,
                       timestamp=datetime.now(timezone.utc).isoformat(),
                       operation_id=operation_id, kind=kind, summary=summary, **details)
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open('a', encoding='utf-8') as f:
                f.write(json.dumps(row, ensure_ascii=False)+'\n')
                f.flush()
            self.rows.append(row)
            return row

    def read(self, after_seq=0, limit=200):
        if type(after_seq) is not int or after_seq < 0:
            raise ValueError('Invalid cursor')
        with self.lock:
            return self.rows[after_seq:after_seq+max(1, min(int(limit), 200))]
