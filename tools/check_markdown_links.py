"""Static local Markdown links check for a CursorCLI working directory."""
from __future__ import annotations

import os
import re
from pathlib import Path
from urllib.parse import unquote, urlsplit


_LINK = re.compile(r'\]\(([^()\s]+)\)')


def inside(root, path):
    resolved = path.resolve()
    return resolved if resolved.is_relative_to(root) else None


def check(root):
    docs = root / 'docs'
    files = [root / 'README.md'] if (root / 'README.md').is_file() else []
    if docs.is_dir() and inside(root, docs) == docs:
        for folder, directories, entries in os.walk(docs):
            base = Path(folder)
            directories[:] = [name for name in directories
                              if inside(root, base / name) == base / name and not name.startswith('.')]
            files.extend(base / name for name in entries if name.endswith('.md'))
            if len(files) > 400:
                raise ValueError('Too many documents for the static check')
    if not files:
        raise ValueError('No README.md or docs Markdown files')
    for path in files:
        if inside(root, path) != path or path.stat().st_size > 1_000_000:
            raise ValueError(f'Unsupported document: {path.relative_to(root)}')
        body = path.read_text(encoding='utf-8-sig')
        for link in _LINK.findall(body):
            url = urlsplit(link)
            if url.scheme or url.netloc or not url.path:
                continue
            target = inside(root, path.parent / unquote(url.path))
            if target is None or not target.exists():
                raise ValueError(f'Missing or out-of-project link in {path.relative_to(root)}')
    return len(files)


if __name__ == '__main__':
    try:
        print(f'MARKDOWN_LINKS_OK ({check(Path.cwd().resolve())} files)')
    except (OSError, ValueError) as error:
        raise SystemExit(str(error))
