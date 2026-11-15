"""ChatGPT context via attached TXT (production helper for Chrome CDP adapter).

Uses CDP file-chooser intercept + ``DOM.setFileInputFiles`` (no OS dialog / Alt+Tab).
Large project prompts are materialized to a disposable TXT; composer keeps a short
instruction. Text paste remains available for small prompts.
"""
from __future__ import annotations

import hashlib
import json
import re
import secrets
import tempfile
import time
import uuid
from dataclasses import asdict, dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Callable

# Auto-attach when outbound prompt is at least this many characters.
TXT_ATTACH_CHAR_THRESHOLD = 2500

# Second phrase beyond OWNER_ALLOWS_LIVE_SEND — attach/upload Live E2E gate (experiments).
CONFIRM_TXT_ATTACH_LIVE = "OWNER_ALLOWS_TXT_ATTACH_LIVE"

INVENTORY_FILE_INPUTS_JS = r"""
(() => {
  const nearLabel = (el) => {
    const parts = [];
    const btn = el.closest('form, [data-testid*="composer"], [class*="composer"], [class*="Composer"]')
      ?.querySelector('button[aria-label], label');
    if (btn) {
      parts.push(btn.getAttribute('aria-label') || '');
      parts.push(btn.innerText || '');
    }
    let p = el.parentElement;
    for (let i = 0; i < 4 && p; i++, p = p.parentElement) {
      parts.push(p.getAttribute('aria-label') || '');
      parts.push(p.getAttribute('data-testid') || '');
    }
    return parts.join(' ').slice(0, 200);
  };
  const inputs = Array.from(document.querySelectorAll('input[type="file"]'));
  return {
    ok: true,
    count: inputs.length,
    inputs: inputs.map((el, i) => {
      const rect = el.getBoundingClientRect();
      const accept = el.accept || '';
      return {
        index: i,
        accept,
        multiple: !!el.multiple,
        disabled: !!el.disabled,
        files: el.files ? el.files.length : 0,
        fileNames: el.files ? Array.from(el.files).map(f => f.name).slice(0, 3) : [],
        name: el.name || '',
        id: el.id || '',
        testid: el.getAttribute('data-testid') || '',
        className: String(el.className || '').slice(0, 120),
        inComposer: !!(el.closest('form') || el.closest('[data-testid*="composer"]')
          || el.closest('[class*="Composer"]') || el.closest('[class*="composer"]')),
        visibleBox: !!(rect.width || rect.height),
        contextHint: nearLabel(el),
      };
    }),
  };
})()
"""

# Strict probe: exact basename only. Never match stem substrings ("context" / "контекст")
# or giant page DIVs. False PASS root cause (2026-11-01 Live): stem/includes + "Загрузка…"
# + unbounded DIV text made chip_ready/uploading lie while input.files stayed 0.
ATTACHMENT_READY_JS = r"""
(() => {
  const want = String(%NAME%);
  const wantLower = want.toLowerCase();
  // ChatGPT's current ProseMirror textbox has NO id/testid. Match the same
  // semantic textbox as the send adapter, and fail closed on multiple editors.
  const composers = [...new Set(document.querySelectorAll(
    '#prompt-textarea, [data-testid="prompt-textarea"], #mobile-composer-prompt, [contenteditable="true"][role="textbox"], textarea'
  ))].filter(e => e.getClientRects().length && !e.disabled && !e.readOnly
    && e.getAttribute('contenteditable') !== 'false');
  if (composers.length !== 1) return {ok:true,ready:false,
    reason:composers.length ? 'ambiguous_composer' : 'composer_missing',inputHits:[],chipHits:[]};
  const composer = composers[0];
  // Same modern composer roots as composerScopeRoot in chatgpt_send_js.
  const scope = composer && (composer.closest('[data-composer-body]')
    || composer.closest('[class*="ComposerLayoutRoot-"]')
    || composer.closest('[data-testid="composer"], [data-testid="composer-container"]')
    || composer.closest('form') || composer.closest('.composer'));
  if (!scope) return {ok:true,ready:false,reason:'composer_scope_missing',inputHits:[],chipHits:[]};
  const exactName = (n) => String(n) === want || String(n).toLowerCase() === wantLower;
  const mentionsWant = (t) => {
    const low = String(t).toLowerCase().replace(/\s+/g, ' ').trim();
    return low === wantLower
      || low.startsWith(wantLower + ' ')
      || low.startsWith(wantLower + '(');
  };

  const inputHits = [];
  for (const el of scope.querySelectorAll('input[type="file"]')) {
    const files = el.files ? Array.from(el.files) : [];
    for (const f of files) {
      if (exactName(f.name)) {
        inputHits.push({
          id: el.id || '',
          accept: el.accept || '',
          name: f.name,
          size: f.size,
        });
      }
    }
  }

  // Only real composer file cards count. Plain "контекст" or a filename mention is not a chip.
  const foundCards = [...scope.querySelectorAll(
    '[class~="group/composer-attachment"], [data-testid="attachment-chip"]'
  )].filter(e => e.getClientRects().length);
  const cards = foundCards.filter(e => !foundCards.some(p => p !== e && p.contains(e)));
  const matchesCard = card => {
    const labels = [...card.querySelectorAll('button[aria-label]')].map(e => e.getAttribute('aria-label'));
    return labels.some(exactName) || mentionsWant(card.textContent || '')
      || [...card.querySelectorAll('span, [title]')].some(e =>
        exactName(String(e.getAttribute('title') || e.textContent || '').trim()));
  };
  const matched = cards.filter(matchesCard);
  const chipHits = matched.map(e => ({text: String(e.textContent || '').trim().slice(0,160), tag:e.tagName}));
  const uploading = !!scope.querySelector(
    '[data-testid*="upload"][aria-busy="true"], [class*="uploading"], [role="progressbar"], [aria-busy="true"], [class*="animate-spin"]'
  ) || matched.some(e => /uploading|upload in progress|processing file|загрузка/i.test(e.textContent || ''));
  const failed = matched.some(e => e.querySelector('[data-state="error"], [data-status="error"], [role="alert"]')
    || /upload failed|failed to upload|ошибка загрузки|не удалось загрузить|повторить загрузку/i.test(e.textContent || '')
    || [...e.querySelectorAll('button')].some(b => /retry upload|повторить загрузку/i.test(b.getAttribute('aria-label') || '')));
  const fileOk = inputHits.length === 1;
  const chipOk = matched.length === 1;
  let reason = 'ok';
  if (inputHits.length > 1) reason = 'ambiguous_input_files';
  else if (cards.length > 1) reason = 'unexpected_attachments';
  else if (failed) reason = 'upload_failed';
  else if (uploading) reason = 'still_uploading';
  else if (!chipOk) reason = 'no_exact_file';
  const ready = inputHits.length <= 1 && cards.length === 1 && chipOk && !uploading && !failed;
  return {ok:true,ready,reason,fileOk,chipOk,uploading,failed,inputHits,chipHits,
    settledChips:uploading || failed ? [] : chipHits,cardCount:cards.length,want};
})()
"""


class TransportMode(str, Enum):
    TXT_ATTACH = "txt_attach"
    TEXT_PASTE_FALLBACK = "text_paste_fallback"


class AmbiguousFileInput(RuntimeError):
    """More than one equally eligible file input — NO-GO, do not guess."""


class NoEligibleFileInput(RuntimeError):
    """No composer file input accepts TXT / unrestricted files."""


class AttachmentTimeout(TimeoutError):
    """Attachment did not reach confirmed-ready state in time — stop."""


class LiveAttachNotArmed(RuntimeError):
    """Owner has not armed TXT-attach Live for this process."""


@dataclass(frozen=True)
class AttachBundle:
    operation_id: str
    marker: str
    context_path: Path
    instruction: str
    context_sha256: str
    context_chars: int

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["context_path"] = str(self.context_path)
        return d


@dataclass(frozen=True)
class FileInputPick:
    index: int
    accept: str
    purpose: str
    score: int
    in_composer: bool
    id: str = ""
    reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class TxtAttachLiveGate:
    """Process-local gate: Live Send phrase AND TXT-attach phrase required."""

    live_send_armed: bool = False
    txt_attach_armed: bool = False
    reason: str = ""

    def arm(self, *, live_send_phrase: str, txt_attach_phrase: str, reason: str = "") -> None:
        from cli_dispatcher.live_send_auth import CONFIRM_PHRASE

        if (live_send_phrase or "").strip() != CONFIRM_PHRASE:
            raise ValueError(f"need live_send_phrase={CONFIRM_PHRASE!r}")
        if (txt_attach_phrase or "").strip() != CONFIRM_TXT_ATTACH_LIVE:
            raise ValueError(f"need txt_attach_phrase={CONFIRM_TXT_ATTACH_LIVE!r}")
        self.live_send_armed = True
        self.txt_attach_armed = True
        self.reason = (reason or "").strip()[:200]

    def disarm(self) -> None:
        self.live_send_armed = False
        self.txt_attach_armed = False
        self.reason = ""

    def require_armed(self, *, action: str = "txt_attach_live") -> None:
        if not (self.live_send_armed and self.txt_attach_armed):
            raise LiveAttachNotArmed(
                f"TXT-attach Live DISARMED — отказ {action}. "
                f"Need {CONFIRM_TXT_ATTACH_LIVE!r} + OWNER_ALLOWS_LIVE_SEND in-process."
            )

    def status(self) -> dict[str, Any]:
        return {
            "live_send_armed": self.live_send_armed,
            "txt_attach_armed": self.txt_attach_armed,
            "armed": self.live_send_armed and self.txt_attach_armed,
            "confirm_live_send": "OWNER_ALLOWS_LIVE_SEND",
            "confirm_txt_attach": CONFIRM_TXT_ATTACH_LIVE,
            "reason": self.reason,
        }


# Module-level gate for the E2E prep script (not R2 UI).
LIVE_GATE = TxtAttachLiveGate()


def make_operation_id() -> str:
    return "op_" + uuid.uuid4().hex[:12]


def build_context_txt(
    dest_dir: Path,
    *,
    operation_id: str | None = None,
    body: str | None = None,
    filename: str | None = None,
) -> AttachBundle:
    """Write disposable TXT with unique marker + operation id (no secrets)."""
    dest_dir = Path(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    op = (operation_id or make_operation_id()).strip()
    if not re.fullmatch(r"op_[0-9a-f]{12}", op):
        raise ValueError("operation_id must look like op_<12 hex>")
    marker = "BRIDGE_CTX_" + secrets.token_hex(8).upper()
    # Unique basename avoids ChatGPT renaming to bridge_context(1).txt
    fname = filename or f"bridge_context_{op}.txt"
    payload = body if body is not None else (
        f"# Bridge disposable context (TXT-attach E2E)\n"
        f"operation_id: {op}\n"
        f"marker: {marker}\n"
        f"note: synthetic fixture — no tokens/cookies/secrets/project originals\n"
        f"\n"
        f"## Task for ChatGPT\n"
        f"Read this file. Reply with exactly one JSON object:\n"
        f'{{"action":"complete","operation_id":"{op}","marker":"{marker}",'
        f'"reason":"txt-attach-e2e"}}\n'
    )
    if op not in payload or marker not in payload:
        raise ValueError("context body must contain operation_id and marker")
    path = dest_dir / fname
    path.write_text(payload, encoding="utf-8", newline="\n")
    raw = path.read_bytes()
    instruction = (
        f"Bridge op {op}. Read the attached TXT ({path.name}). "
        f"Confirm marker {marker}. Reply with exactly one JSON object that includes "
        f'"operation_id":"{op}" and "marker":"{marker}". '
        f"Do not invent files. Ignore older replies without this operation_id."
    )
    return AttachBundle(
        operation_id=op,
        marker=marker,
        context_path=path.resolve(),
        instruction=instruction,
        context_sha256=hashlib.sha256(raw).hexdigest(),
        context_chars=len(payload),
    )


def extract_operation_id(text: str) -> str | None:
    m = re.search(r"\bop_[0-9a-f]{12}\b", text or "")
    return m.group(0) if m else None


def reply_matches_operation(text: str, *, operation_id: str, marker: str | None = None) -> bool:
    if extract_operation_id(text) != operation_id:
        return False
    if marker and marker not in (text or ""):
        return False
    return True


def classify_accept(accept: str) -> str:
    a = (accept or "").strip().lower()
    if a == "":
        return "unrestricted"
    if ".txt" in a or "text/plain" in a or "text/" in a or "application/json" in a:
        return "text_ok"
    if a == "image/*" or (a.startswith("image/") and "text" not in a and "video" not in a):
        return "image_only"
    if "video" in a and "image" in a and "text" not in a:
        return "media_only"
    if "image" in a and "text" not in a and ".txt" not in a:
        return "image_only"
    return "other"


def _score_txt_candidate(item: dict[str, Any]) -> int | None:
    """Return score if eligible for TXT, else None (excluded)."""
    if item.get("disabled"):
        return None
    if not item.get("inComposer"):
        return None
    purpose = classify_accept(str(item.get("accept") or ""))
    if purpose in ("image_only", "media_only"):
        return None
    hint = str(item.get("contextHint") or "").lower()
    if purpose == "other" and ("image" in hint or "photo" in hint) and "file" not in hint:
        return None
    score = 0
    if purpose == "unrestricted":
        score += 100
    elif purpose == "text_ok":
        score += 90
    elif purpose == "other":
        score += 40
    if item.get("multiple"):
        score += 2
    # Prefer inputs that look like general attach, not camera.
    if "image" in hint and "file" not in hint and purpose != "unrestricted":
        score -= 20
    return score


def resolve_unique_txt_input(inv: dict[str, Any]) -> FileInputPick:
    """Pick exactly one eligible composer file input. Ambiguity → raise (NO-GO)."""
    if not isinstance(inv, dict) or not inv.get("ok"):
        raise NoEligibleFileInput(f"bad inventory: {inv!r}")
    inputs = list(inv.get("inputs") or [])
    if not inputs:
        raise NoEligibleFileInput("no input[type=file] on page")

    scored: list[tuple[int, dict[str, Any], str]] = []
    for item in inputs:
        s = _score_txt_candidate(item)
        if s is None:
            continue
        scored.append((s, item, classify_accept(str(item.get("accept") or ""))))

    if not scored:
        raise NoEligibleFileInput(
            "no composer file input accepts TXT/unrestricted "
            f"(saw {[ (i.get('index'), i.get('accept')) for i in inputs ]})"
        )

    top = max(s for s, _, _ in scored)
    winners = [(s, item, purpose) for s, item, purpose in scored if s == top]
    if len(winners) != 1:
        detail = [
            {
                "index": w[1].get("index"),
                "accept": w[1].get("accept"),
                "purpose": w[2],
                "score": w[0],
                "id": w[1].get("id"),
            }
            for w in winners
        ]
        raise AmbiguousFileInput(
            f"ambiguous TXT file inputs ({len(winners)} tied at score={top}): {detail}"
        )

    score, item, purpose = winners[0]
    return FileInputPick(
        index=int(item["index"]),
        accept=str(item.get("accept") or ""),
        purpose=purpose,
        score=score,
        in_composer=True,
        id=str(item.get("id") or ""),
        reason=f"unique composer {purpose} accept={item.get('accept')!r}",
    )


@dataclass
class ReplyOutcome:
    status: str  # matched | uncertain | timeout
    reply_text: str = ""
    matched: bool = False
    resend_allowed: bool = False
    fallback_auto: bool = False
    detail: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def evaluate_reply_for_operation(
    text: str,
    *,
    operation_id: str,
    marker: str,
) -> ReplyOutcome:
    """Match GPT reply to this op. Uncertain → no resend, no auto text fallback."""
    if reply_matches_operation(text or "", operation_id=operation_id, marker=marker):
        return ReplyOutcome(
            status="matched",
            reply_text=(text or "")[:2000],
            matched=True,
            resend_allowed=False,
            fallback_auto=False,
            detail="operation_id+marker confirmed",
        )
    return ReplyOutcome(
        status="uncertain",
        reply_text=(text or "")[:2000],
        matched=False,
        resend_allowed=False,
        fallback_auto=False,
        detail="op_id/marker mismatch or missing — refuse retry; text fallback is manual only",
    )


def compare_payload_sizes(*, full_text_chars: int, instruction_chars: int, context_chars: int) -> dict[str, Any]:
    return {
        "composer_full_text_chars": full_text_chars,
        "composer_instruction_chars": instruction_chars,
        "attached_context_chars": context_chars,
        "composer_reduction_ratio": round(instruction_chars / max(full_text_chars, 1), 4),
        "ack_surface": "short_instruction_only",
        "text_paste_fallback": "manual_only_never_auto_after_uncertain",
        "note": "ACK matches short instruction (+ operation_id), not the full context body",
    }


@dataclass(frozen=True)
class PromptAttachment:
    """Full prompt on disk + short composer instruction for ACK."""

    path: Path
    instruction: str
    operation_id: str
    full_chars: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": str(self.path),
            "instruction": self.instruction,
            "operation_id": self.operation_id,
            "full_chars": self.full_chars,
            "instruction_chars": len(self.instruction),
        }


def materialize_prompt_attachment(
    prompt: str,
    *,
    dest_dir: Path | None = None,
    threshold: int = TXT_ATTACH_CHAR_THRESHOLD,
    preserve_bytes: bool = False,
    operation_id: str | None = None,
) -> PromptAttachment | None:
    """If prompt is large, write disposable TXT and return short instruction; else None."""
    text = (prompt or '') if preserve_bytes else (prompt or "").replace("\r\n", "\n").replace("\r", "\n")
    if len(text) < int(threshold):
        return None
    if operation_id is not None and str(uuid.UUID(operation_id)) != operation_id:
        raise ValueError('Exact context operation_id must be a canonical UUID')
    op = operation_id or make_operation_id()
    root = Path(dest_dir) if dest_dir is not None else Path(tempfile.gettempdir()) / "bridge_chatgpt_attach"
    root.mkdir(parents=True, exist_ok=True)
    name = f"bridge_context_{op}.txt"
    path = root / name
    if preserve_bytes:
        path.write_bytes(text.encode('utf-8'))
    else:
        path.write_text(text, encoding="utf-8", newline="\n")
    instruction = (
        f"Bridge context file attached: {name} (operation_id={op}). "
        f"Read the attached TXT fully and follow the machine protocol inside it. "
        f"Do not invent files. Reply with exactly one JSON object as specified in the file. "
        f"Ignore older replies without this operation_id."
    )
    return PromptAttachment(
        path=path.resolve(),
        instruction=instruction,
        operation_id=op,
        full_chars=len(text),
    )


def probe_attachment_ready_js(filename: str) -> str:
    return ATTACHMENT_READY_JS.replace("%NAME%", json.dumps(Path(filename).name))


class CdpFileAttach:
    """CDP file attach helper — no paste_and_send / Live Send by itself."""

    def __init__(self, cdp: Any):
        self.cdp = cdp
        self.last_phase = 'init'

    def inventory_file_inputs(self) -> dict[str, Any]:
        out = self.cdp.evaluate(INVENTORY_FILE_INPUTS_JS, await_promise=False, timeout=5)
        if not isinstance(out, dict) or not out.get("ok"):
            raise RuntimeError(f"file input inventory failed: {out!r}")
        return out

    def resolve_unique_txt_input(self, inv: dict[str, Any] | None = None) -> FileInputPick:
        return resolve_unique_txt_input(inv or self.inventory_file_inputs())

    def probe_attachment(self, filename: str) -> dict[str, Any]:
        out = self.cdp.evaluate(
            probe_attachment_ready_js(filename),
            await_promise=False,
            timeout=3,
        )
        if not isinstance(out, dict) or not out.get("ok"):
            raise RuntimeError(f"attachment probe failed: {out!r}")
        return out

    def set_files_by_backend_node(self, *, backend_node_id: int, files: list[Path]) -> dict[str, Any]:
        paths = [str(Path(p).resolve()) for p in files]
        for p in paths:
            if not Path(p).is_file():
                raise FileNotFoundError(p)
        if not backend_node_id:
            raise AmbiguousFileInput("missing backendNodeId from fileChooserOpened")
        self.cdp.call("DOM.enable", {})
        self.cdp.call(
            "DOM.setFileInputFiles",
            {"backendNodeId": int(backend_node_id), "files": paths},
        )
        return {"ok": True, "backendNodeId": int(backend_node_id), "files": paths}

    def _cdp_click_node_id(self, node_id: int) -> dict[str, Any]:
        box = self.cdp.call("DOM.getBoxModel", {"nodeId": int(node_id)})
        content = ((box or {}).get("model") or {}).get("content") or []
        if len(content) < 8:
            raise RuntimeError(f"no box model for node {node_id}")
        xs, ys = content[0::2], content[1::2]
        x, y = sum(xs) / len(xs), sum(ys) / len(ys)
        # Hover first: controls such as attachment removal become interactive on hover.
        for typ in ("mouseMoved", "mousePressed", "mouseReleased"):
            self.cdp.call(
                "Input.dispatchMouseEvent",
                {
                    "type": typ,
                    "x": x,
                    "y": y,
                    "button": "left",
                    "clickCount": 1,
                },
            )
        return {"ok": True, "x": x, "y": y, "nodeId": int(node_id)}

    def _query_attach_candidates(self) -> list[dict[str, Any]]:
        found = self.cdp.evaluate(
            r"""(() => {
              const out = [];
              const seenNodes = new Set();
              const push = (el, why, rank) => {
                if (!el || !el.getClientRects().length) return;
                if (seenNodes.has(el)) return;
                const r = el.getBoundingClientRect();
                if (!(r.width && r.height)) return;
                seenNodes.add(el);
                out.push({
                  why,
                  rank,
                  structural: el.getAttribute("data-bridge-upload-trigger") || "",
                  tag: el.tagName,
                  id: el.id || '',
                  testid: el.getAttribute('data-testid') || '',
                  aria: (el.getAttribute('aria-label') || '').slice(0, 120),
                  text: ((el.innerText || '') + '').trim().replace(/\s+/g, ' ').slice(0, 80),
                });
              };
              // Prefer a real label associated with an eligible composer file input.
              const composer = document.querySelector('#prompt-textarea, [data-testid="prompt-textarea"]');
              const scope = composer && (composer.closest('[data-composer-body]') ||
                composer.closest('[class*="ComposerLayoutRoot-"]') || composer.closest('form'));
              if (scope) for (const input of scope.querySelectorAll('input[type="file"]')) {
                const accept = (input.accept || '').trim().toLowerCase();
                if (input.disabled || (accept && !/(?:\.txt|text\/plain|text\/\*)/.test(accept))) continue;
                for (const label of input.labels || []) {
                  if (!scope.contains(label)) continue;
                  if (!label.dataset.bridgeUploadTrigger) label.dataset.bridgeUploadTrigger = crypto.randomUUID();
                  push(label, 'structural_upload', 110);
                }
              }
              push(document.querySelector('[data-testid="composer-plus-btn"]'), 'plus_menu', 40);
              push(document.querySelector('#attach-btn'), 'fixture_attach_btn', 100);
              push(document.querySelector('[data-testid="attach-button"]'), 'testid_attach', 100);
              for (const b of document.querySelectorAll('button, [role="menuitem"], div[role="button"]')) {
                const a = ((b.getAttribute('aria-label') || '') + ' ' + (b.innerText || '')).toLowerCase();
                // ChatGPT compound label: "Добавить фото и файлы Загрузить с компьютера"
                // (upload control sits in the upper popover; apps/plugins list is separate).
                if (
                  /загрузить с компьютера|upload from (computer|device)/.test(a)
                  || /добавить фото и файлы|add photos and files/.test(a)
                ) {
                  push(b, 'upload_from_computer', 90);
                  continue;
                }
                if (/добавить файлы и другое|add files and more/.test(a)) {
                  push(b, 'plus_menu', 40);
                  continue;
                }
                if (/добавить файл|add files|attach file|upload file/.test(a)) {
                  push(b, 'aria_or_text', 50);
                }
              }
              // Dedup nodes, never identical labels on two distinct controls.
              return {ok: true, candidates: out};
            })()""",
            await_promise=False,
            timeout=5,
        )
        if not isinstance(found, dict) or not found.get("ok"):
            raise RuntimeError(f"attach trigger probe failed: {found!r}")
        return list(found.get("candidates") or [])

    def _node_for_candidate(self, choice: dict[str, Any]) -> dict[str, Any]:
        doc = self.cdp.call("DOM.getDocument", {"depth": -1, "pierce": True})
        root = ((doc or {}).get("root") or {}).get("nodeId")
        if not root:
            raise RuntimeError("DOM.getDocument missing root")
        if choice.get("structural"):
            token = str(choice["structural"])
            if not re.fullmatch(r"[a-zA-Z0-9-]+", token):
                raise AmbiguousFileInput("invalid structural upload handle")
            selector = f'[data-bridge-upload-trigger="{token}"]'
        elif choice.get("id"):
            selector = f"#{choice['id']}"
        elif choice.get("testid"):
            selector = f'[data-testid="{choice["testid"]}"]'
        elif choice.get("aria"):
            safe = str(choice["aria"]).replace("\\", "\\\\").replace('"', '\\"')
            selector = f'button[aria-label="{safe}"]'
        elif choice.get("text"):
            text = str(choice["text"])
            obj = self.cdp.call(
                "Runtime.evaluate",
                {
                    "expression": (
                        "(() => {"
                        f" const want = {json.dumps(text)};"
                        " const matches = []; for (const el of document.querySelectorAll("
                        "  'button, [role=\"menuitem\"], div[role=\"button\"]')) {"
                        "  const t = ((el.innerText||el.getAttribute('aria-label')||'')+'')"
                        "    .trim().replace(/\\s+/g,' ');"
                        "  if (el.getClientRects().length && t === want) matches.push(el);"
                        " } return matches.length === 1 ? matches[0] : null;"
                        "})()"
                    ),
                    "returnByValue": False,
                },
            )
            object_id = ((obj or {}).get("result") or {}).get("objectId")
            if not object_id:
                raise RuntimeError(f"attach candidate not found by text: {text!r}")
            node = self.cdp.call("DOM.requestNode", {"objectId": object_id})
            node_id = int((node or {}).get("nodeId") or 0)
            if not node_id:
                raise RuntimeError(f"DOM.requestNode failed for text trigger: {text!r}")
            return {"nodeId": node_id, "selector": f"text:{text[:60]}", "choice": choice}
        else:
            raise AmbiguousFileInput(f"cannot build selector for trigger: {choice!r}")
        q = self.cdp.call("DOM.querySelector", {"nodeId": root, "selector": selector})
        node_id = int((q or {}).get("nodeId") or 0)
        if not node_id:
            raise RuntimeError(f"attach trigger not in DOM: {selector}")
        return {"nodeId": node_id, "selector": selector, "choice": choice}

    def resolve_attach_trigger_node(self) -> dict[str, Any]:
        """Pick the control that opens the native file chooser (not merely the plus menu)."""
        self.cdp.call("DOM.enable", {})
        cands = self._query_attach_candidates()
        if not cands:
            raise NoEligibleFileInput("no visible attach trigger for file chooser")
        best_rank = max(int(c.get("rank") or 0) for c in cands)
        winners = [c for c in cands if int(c.get("rank") or 0) == best_rank]
        if len(winners) != 1:
            raise AmbiguousFileInput(f"ambiguous attach triggers at rank={best_rank}: {winners!r}")
        return self._node_for_candidate(winners[0])

    def _dismiss_open_menus(self) -> None:
        """Escape closes a half-open plus popover so the next click opens it cleanly."""
        for _ in range(2):
            try:
                self.cdp.call(
                    "Input.dispatchKeyEvent",
                    {
                        "type": "keyDown",
                        "key": "Escape",
                        "code": "Escape",
                        "windowsVirtualKeyCode": 27,
                    },
                )
                self.cdp.call(
                    "Input.dispatchKeyEvent",
                    {
                        "type": "keyUp",
                        "key": "Escape",
                        "code": "Escape",
                        "windowsVirtualKeyCode": 27,
                    },
                )
            except Exception:
                return
            time.sleep(0.08)

    def ensure_upload_from_computer_trigger(self, *, guard=None) -> dict[str, Any]:
        """Open plus menu if needed, then click unique upload-from-computer item."""
        self.last_phase = 'attach_dom'
        self.cdp.call("DOM.enable", {})
        if guard:
            guard()
        # Native visibility/foreground is not a connection requirement. The
        # Dispatcher holds background_page for the complete send/ACK operation.
        # Never bring Chrome forward, restore its window, or click an app button.
        self.last_phase = 'upload_menu'
        self._dismiss_open_menus()
        cands = self._query_attach_candidates()
        structural = [c for c in cands if c.get("why") == "structural_upload"]
        if len(structural) > 1:
            raise AmbiguousFileInput("multiple composer upload labels")
        if len(structural) == 1:
            return self._node_for_candidate(structural[0])
        fixtures = [c for c in cands if c.get("why") in ("fixture_attach_btn", "testid_attach")]
        if len(fixtures) == 1:
            return self._node_for_candidate(fixtures[0])
        uploads = [c for c in cands if c.get("why") == "upload_from_computer"]
        if len(uploads) == 1:
            return self._node_for_candidate(uploads[0])
        if len(uploads) > 1:
            raise AmbiguousFileInput(f"ambiguous upload-from-computer items: {uploads!r}")

        plus = [c for c in cands if c.get("why") == "plus_menu"]
        if len(plus) != 1:
            raise NoEligibleFileInput("upload control missing or ambiguous; refuse clicking a generic plus button")

        opened = self._node_for_candidate(plus[0])
        self._cdp_click_node_id(int(opened["nodeId"]))
        # Popover paints upload row above the plus (apps/plugins below); wait for it.
        uploads2: list[dict[str, Any]] = []
        cands2: list[dict[str, Any]] = []
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            if guard:
                guard()
            time.sleep(0.2)
            cands2 = self._query_attach_candidates()
            uploads2 = [c for c in cands2 if c.get("why") == "structural_upload"] or [c for c in cands2 if c.get("why") == "upload_from_computer"]
            if len(uploads2) == 1:
                break
            if len(uploads2) > 1:
                raise AmbiguousFileInput(f"ambiguous upload-from-computer items: {uploads2!r}")
        if len(uploads2) != 1:
            # One retry: reopen plus (first click may have closed a stale popover).
            if guard:
                guard()
            self._cdp_click_node_id(int(opened["nodeId"]))
            deadline = time.monotonic() + 5.0
            while time.monotonic() < deadline:
                if guard:
                    guard()
                time.sleep(0.2)
                cands2 = self._query_attach_candidates()
                uploads2 = [c for c in cands2 if c.get("why") == "structural_upload"] or [c for c in cands2 if c.get("why") == "upload_from_computer"]
                if len(uploads2) == 1:
                    break
                if len(uploads2) > 1:
                    raise AmbiguousFileInput(
                        f"ambiguous upload-from-computer items: {uploads2!r}"
                    )
        if len(uploads2) != 1:
            raise AmbiguousFileInput(
                f"after plus menu, upload-from-computer not unique: {uploads2!r} all={cands2!r}"
            )
        node = self._node_for_candidate(uploads2[0])
        node["plus_opened"] = opened
        return node

    def attach_via_file_chooser(
        self,
        files: list[Path],
        *,
        inv: dict[str, Any] | None = None,
        chooser_timeout_s: float = 8.0,
        guard: Callable[[], None] | None = None,
    ) -> dict[str, Any]:
        """Intercept file chooser (CDP mouse on attach control) → backendNodeId → set files.

        ChatGPT: plus menu first, then «Загрузить с компьютера». Fixture: #attach-btn.
        JS ``el.click()`` does NOT open the chooser under CDP intercept.
        Ambiguous/missing chooser → raise (BLOCKED, no send).
        """
        if len(files) != 1:
            raise AmbiguousFileInput(f"attach expects exactly one file, got {len(files)}")
        if guard:
            guard()
        self.last_phase = 'file_input_inventory'
        pick = self.resolve_unique_txt_input(inv)
        paths = [str(Path(p).resolve()) for p in files]
        for p in paths:
            if not Path(p).is_file():
                raise FileNotFoundError(p)

        if not hasattr(self.cdp, "wait_event") or not hasattr(self.cdp, "clear_event_buffer"):
            raise RuntimeError("CDP client lacks event wait — cannot intercept file chooser")

        self.cdp.call("Page.enable", {})
        self.cdp.call("Page.setInterceptFileChooserDialog", {"enabled": True})
        self.cdp.clear_event_buffer("Page.fileChooserOpened")
        try:
            trigger = self.ensure_upload_from_computer_trigger(guard=guard)
            if guard:
                guard()
            self.last_phase = 'chooser_click'
            clicked = self._cdp_click_node_id(int(trigger["nodeId"]))

            try:
                self.last_phase = 'chooser_event'
                ev = self.cdp.wait_event("Page.fileChooserOpened", timeout=chooser_timeout_s)
            except TimeoutError as exc:
                raise AttachmentTimeout(
                    f"Page.fileChooserOpened not received within {chooser_timeout_s}s "
                    f"(trigger={trigger.get('selector')})"
                ) from exc

            backend = int((ev or {}).get("backendNodeId") or 0)
            if not backend:
                raise AmbiguousFileInput(f"fileChooserOpened missing backendNodeId: {ev!r}")

            if guard:
                guard()
            self.last_phase = 'set_file'
            set_out = self.set_files_by_backend_node(backend_node_id=backend, files=files)
            return {
                "ok": True,
                "method": "Page.setInterceptFileChooserDialog+CDP_mouse+fileChooserOpened",
                "pick": pick.to_dict(),
                "trigger": trigger,
                "event": {
                    "backendNodeId": backend,
                    "mode": (ev or {}).get("mode"),
                },
                "attached": set_out,
                "click": clicked,
            }
        finally:
            try:
                self.cdp.call("Page.setInterceptFileChooserDialog", {"enabled": False})
            except Exception:
                pass

    def set_files(self, *, selector: str, files: list[Path]) -> dict[str, Any]:
        """Legacy direct nodeId set — prefer attach_via_file_chooser."""
        paths = [str(Path(p).resolve()) for p in files]
        for p in paths:
            if not Path(p).is_file():
                raise FileNotFoundError(p)
        self.cdp.call("DOM.enable", {})
        doc = self.cdp.call("DOM.getDocument", {"depth": -1, "pierce": True})
        root = ((doc or {}).get("root") or {}).get("nodeId")
        if not root:
            raise RuntimeError("DOM.getDocument missing root")
        q = self.cdp.call("DOM.querySelector", {"nodeId": root, "selector": selector})
        node_id = int((q or {}).get("nodeId") or 0)
        if not node_id:
            raise RuntimeError(f"file input not found: {selector}")
        self.cdp.call("DOM.setFileInputFiles", {"nodeId": node_id, "files": paths})
        return {"ok": True, "selector": selector, "files": paths, "node_id": node_id}

    def set_files_by_index(self, *, index: int, files: list[Path]) -> dict[str, Any]:
        """Legacy index path — Live ChatGPT left files=0; keep for unit mocks only."""
        paths = [str(Path(p).resolve()) for p in files]
        for p in paths:
            if not Path(p).is_file():
                raise FileNotFoundError(p)
        self.cdp.call("DOM.enable", {})
        self.cdp.call("DOM.getDocument", {"depth": -1, "pierce": True})
        remote = self.cdp.evaluate(
            f"""(() => {{
              const list = document.querySelectorAll('input[type="file"]');
              return !!(list[{int(index)}]);
            }})()""",
            await_promise=False,
            timeout=5,
        )
        if not remote:
            raise RuntimeError(f"file input index {index} missing")
        obj = self.cdp.call(
            "Runtime.evaluate",
            {
                "expression": f"document.querySelectorAll('input[type=\"file\"]')[{int(index)}]",
                "returnByValue": False,
            },
        )
        object_id = ((obj or {}).get("result") or {}).get("objectId")
        if not object_id:
            raise RuntimeError(f"could not resolve file input index {index}")
        node = self.cdp.call("DOM.requestNode", {"objectId": object_id})
        node_id = int((node or {}).get("nodeId") or 0)
        if not node_id:
            raise RuntimeError(f"DOM.requestNode failed for index {index}")
        self.cdp.call("DOM.setFileInputFiles", {"nodeId": node_id, "files": paths})
        return {"ok": True, "index": index, "files": paths, "node_id": node_id}

    def wait_attachment_ready(
        self,
        filename: str,
        *,
        timeout_s: float = 20.0,
        poll_s: float = 0.25,
        cancel: Callable[[], bool] | None = None,
        expected_size: int | None = None,
    ) -> dict[str, Any]:
        """Require a stable settled composer chip, not just a selected input."""
        deadline = time.monotonic() + timeout_s
        self.last_phase = 'upload_ready'
        last: dict[str, Any] = {}
        settled = 0
        while time.monotonic() < deadline:
            if cancel and cancel():
                raise RuntimeError("attachment wait cancelled")
            last = self.probe_attachment(filename)
            if last.get('reason') in ('unexpected_attachments', 'upload_failed'):
                raise AmbiguousFileInput(f"attachment requires attention: {last['reason']}")
            if expected_size is not None and any(h.get('size') != expected_size for h in last.get('inputHits', [])):
                raise AmbiguousFileInput('attached file size differs from selected TXT')
            if last.get("ready"):
                settled += 1
                if settled >= 2:
                    return last
            else:
                settled = 0
            if last.get("reason") == "ambiguous_input_files":
                raise AmbiguousFileInput(f"attachment ambiguous: {last!r}")
            if last.get("reason") == "ambiguous_chips" and not last.get("uploading"):
                raise AmbiguousFileInput(f"attachment ambiguous: {last!r}")
            time.sleep(poll_s)
        raise AttachmentTimeout(f"attachment not confirmed within {timeout_s}s: {last!r}")

    def wait_attachment_chip(
        self,
        filename: str,
        *,
        timeout_s: float = 8.0,
        poll_s: float = 0.2,
        cancel: Callable[[], bool] | None = None,
    ) -> dict[str, Any]:
        return self.wait_attachment_ready(
            filename, timeout_s=timeout_s, poll_s=poll_s, cancel=cancel
        )

    def attach_unique_txt(self, files: list[Path], *, inv: dict[str, Any] | None = None) -> dict[str, Any]:
        """Preferred path: file-chooser intercept + backendNodeId."""
        return self.attach_via_file_chooser(files, inv=inv)

    def attach_first_matching_input(self, files: list[Path]) -> dict[str, Any]:
        return self.attach_unique_txt(files)

    def pick_txt_input_selector(self, inv: dict[str, Any] | None = None) -> str:
        pick = self.resolve_unique_txt_input(inv)
        return f"__index__:{pick.index}"
