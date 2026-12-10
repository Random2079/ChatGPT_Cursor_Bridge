"""Atomic local state replacement; bounded Windows sharing-handle retries only."""
import os
from pathlib import Path
import tempfile
import time


def write_state(path: Path, text: str, *, replace=True):
    path.parent.mkdir(parents=True, exist_ok=True)
    # Unique sibling, not the same .tmp name shared by independent store objects.
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', newline='',
            dir=path.parent, prefix=path.name+'.', suffix='.tmp', delete=False) as file:
        file.write(text)
        file.flush()
        os.fsync(file.fileno())
        temporary = Path(file.name)
    for attempt in range(8):
        try:
            if replace:
                temporary.replace(path)
            elif os.name == 'nt':
                temporary.rename(path)  # On Windows rename fails if the destination exists.
            else:
                os.link(temporary, path)
                temporary.unlink()
            return
        except FileExistsError:
            if not replace:
                temporary.unlink()
            raise
        except OSError as exc:
            if getattr(exc, 'winerror', None) not in (5, 32, 33) or attempt == 7:
                # Keep both the original and failed replacement for diagnosis.
                raise
            time.sleep(.03 * (attempt+1))
