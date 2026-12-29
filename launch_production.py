"""Start the persistent Production service on a prepared Native Messaging channel."""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--data-dir', type=Path, help='Default: %%LOCALAPPDATA%%\\Bridge')
    parser.add_argument('--inbox', type=Path, help='Prepared Native Messaging channel directory')
    parser.add_argument('--dry-ui', action='store_true', help='Start and close the backend without a window')
    args = parser.parse_args(argv)

    from cli_dispatcher.automatic_send_auth import reset_process_state as reset_send
    from cli_dispatcher.desktop_production import make_production_service
    from cli_dispatcher.gpt_return_auth import reset_process_state as reset_return
    from cli_dispatcher.live_send_auth import disarm_live_send
    from cli_dispatcher.storage_root import production_root

    try:
        root = (args.data_dir or production_root()).resolve()
        disarm_live_send()
        reset_send()
        reset_return()
        service = make_production_service(root, channel_dir=args.inbox)
        try:
            if args.dry_ui:
                print('Production backend ready; Native Messaging relay ready; live send DISARMED')
            else:
                from desktop_fixture_main import launch
                if os.name == 'nt':
                    import ctypes
                    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID('Yan.DS.BridgeProduction')
                launch(service, root, title='Bridge Production — проекты и задачи',
                       taskbar_apply=lambda *_args, **_kwargs: None, show_when_ready=True)
        finally:
            if not service.closed:
                service.close()
    except (OSError, RuntimeError, TypeError, ValueError) as exc:
        print(f'Bridge production: {exc}', file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
