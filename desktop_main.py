"""Production React entry: R2 disposable hello sandbox + real providers.

Fixture agents stay in desktop_fixture_main.py. This entry wires Chrome GPT +
Cursor Auto through the EXISTING ProjectLoopRunner via DesktopService only for
a marked disposable sandbox. Live Send is NOT performed at startup — consent
stays in Python, and owner must confirm separately after GO.
"""
from __future__ import annotations

import argparse
import os
import tempfile
from pathlib import Path

from cli_dispatcher.desktop_r2 import DEFAULT_PIN_HINT, make_r2_service
from desktop_fixture_main import launch


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        '--data-dir',
        type=Path,
        default=Path(tempfile.gettempdir()) / 'Bridge-React-R2-hello',
        help='Isolated disposable R2 root (BRIDGE_R2_SANDBOX marker).',
    )
    parser.add_argument(
        '--pin',
        default=os.environ.get('BRIDGE_R2_CHROME_PIN', DEFAULT_PIN_HINT),
        help='ChatGPT /c/ conversation id (test chat only).',
    )
    parser.add_argument('--port', type=int, default=int(os.environ.get('BRIDGE_R2_CDP_PORT', '9222')))
    parser.add_argument(
        '--dry-ui',
        action='store_true',
        help='Build service and print snapshot; do not open WebView (no send).',
    )
    args = parser.parse_args()
    service = make_r2_service(args.data_dir, pin=args.pin, port=args.port)
    snap = service.get_snapshot()
    if args.dry_ui:
        print(
            f"R2 ready (no Live Send): sandbox={snap.get('sandbox')} "
            f"fixture={snap.get('fixture')} project={snap['projects'][0]['path']} "
            f"pin={snap.get('chrome_session_id')}"
        )
        service.close()
        return
    # Window title is honest: real providers are wired, but send needs owner consent.
    launch(
        service,
        args.data_dir,
        title='Bridge R2 — disposable hello (Live Send только после явного «да»)',
    )


if __name__ == '__main__':
    main()
