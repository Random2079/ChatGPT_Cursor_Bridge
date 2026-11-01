"""Production React entry: R2 disposable hello sandbox + real providers.

Fixture agents stay in desktop_fixture_main.py. This entry wires Chrome GPT +
Cursor Auto through the EXISTING ProjectLoopRunner via DesktopService only for
a marked disposable sandbox. Startup is DISARMED. Preview never authorizes sends;
the user explicitly permits GPT planning, then separately approves execution.
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path

from cli_dispatcher.desktop_r2 import DEFAULT_PIN_HINT, default_r2_data_dir
from cli_dispatcher.desktop_r3 import make_r3_service
from cli_dispatcher.live_send_auth import is_live_send_armed, disarm_live_send, arm_live_send
from cli_dispatcher.react_win_taskbar_r2 import apply_to_webview_window as apply_r2_taskbar
from cli_dispatcher.react_win_taskbar_r2 import set_process_aumid as set_r2_aumid
from desktop_fixture_main import launch


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument(
        '--data-dir',
        type=Path,
        default=default_r2_data_dir(),
        help='Isolated disposable R2 root (BRIDGE_R2_SANDBOX marker). Same as preflight.',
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
    parser.add_argument('--live-send-confirm', default=None,
                        help='Separate explicit owner approval, process-local; omitted = DISARMED.')
    args = parser.parse_args()
    disarm_live_send()
    if args.live_send_confirm is not None:
        arm_live_send(confirm_phrase=args.live_send_confirm, reason='explicit-owner-cli')
    # Never auto-arm. Explicit owner CLI only (not invoked here).
    set_r2_aumid()
    # R3 wraps R2 hello + disposable local copies; same runner / DISARMED default.
    service = make_r3_service(args.data_dir, pin=args.pin, port=args.port)
    snap = service.get_snapshot()
    if args.dry_ui:
        print(
            f"R3 dry-ui: sandbox={snap.get('sandbox')} fixture={snap.get('fixture')} "
            f"mode={snap.get('mode')} readiness={snap.get('readiness')} "
            f"live_send_armed={snap.get('live_send_armed')} "
            f"(process_armed={is_live_send_armed()}) "
            f"gpt={snap.get('gpt_status')} cursor={snap.get('cursor_status')} "
            f"can_add={snap.get('can_add_projects')} projects={len(snap.get('projects') or [])} "
            f"project={snap['projects'][0]['path']} pin={snap.get('chrome_session_id')} "
            f"data_dir={args.data_dir}"
        )
        service.close()
        return
    from cli_dispatcher.chrome_connection import ChromeConnection
    service.connection = ChromeConnection(args.pin, args.port)
    service.ensure_connection()  # Read-only bootstrap; never grants task/send permission.
    launch(
        service,
        args.data_dir,
        title='Bridge R2 — проекты и задачи',
        taskbar_apply=apply_r2_taskbar,
        show_when_ready=True,
    )


if __name__ == '__main__':
    main()
