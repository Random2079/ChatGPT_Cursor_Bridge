"""B-IMG.2b build: assemble a TEST build of the Chrome extension (working build untouched).

Output: work/bimg2b/extension_test/
  * base files copied from experiments/chrome_handoff/extension
  * manifest: test version 0.2.6, with debugger and downloads permissions
  * capture_find.js: DOM walk + pure selection/refusal logic (testable offline)
  * worker.js: capture_check handler (attach → capture → detach in finally)
  * popup.html/js: «📷 Проверить захват» + delay for the background-tab test + preview

Nothing in experiments/ is modified. Run again to regenerate.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]  # repo root (this file lives in tools/)
SRC = ROOT / "experiments" / "chrome_handoff" / "extension"
DST = ROOT / "work" / "bimg2b" / "extension_test"  # gitignored build output

CAPTURE_FIND = r"""// B-IMG.2b — find ONE graphical UI mockup block in the pinned ChatGPT chat.
// Pure selection logic (BridgeCapture.select) is unit-tested offline without a DOM.
(function () {
  const roleSel = '[data-message-author-role],[data-conversation-role]';
  const roleOf = e => (e.getAttribute('data-message-author-role')
                    || e.getAttribute('data-conversation-role') || '').toLowerCase();

  // Textual blocks we must NOT treat as a visual mockup.
  const TEXTUAL = new Set(['table', 'pre', 'code', 'blockquote']);

  function isGraphical(el) {
    const tag = el.tagName.toLowerCase();
    if (TEXTUAL.has(tag)) return false;
    if (tag === 'img' || tag === 'canvas' || tag === 'iframe') return true;
    if (tag === 'svg') return true;                 // filtered by size below
    if (tag === 'figure') return true;
    const cls = (el.className || '').toString();
    return /artifact|mockup|preview|screenshot/i.test(cls);
  }

  // Same rule for a plain descriptor {tag, cls} — used as a second guard in select(),
  // so a caller can never smuggle a table/code block into the capture path.
  function isGraphicalTag(tag, cls) {
    const t = String(tag || '').toLowerCase();
    if (TEXTUAL.has(t)) return false;
    if (t === 'img' || t === 'canvas' || t === 'iframe' || t === 'svg' || t === 'figure') return true;
    return /artifact|mockup|preview|screenshot/i.test(String(cls || ''));
  }

  // ---- Layout container detection -------------------------------------------
  // A chart/image inside a mockup is usually just the plot area; heading, stats,
  // cards and buttons live on ancestors. Walk up and take the widest ancestor that
  // still looks like ONE layout block (adds content) and not the whole message.
  function chainOf(el, stopEl) {
    const chain = [];
    let n = el;
    for (let i = 0; i < 12 && n && n !== document.body; i++) {
      const r = n.getBoundingClientRect();
      const cs = getComputedStyle(n);
      const bg = cs.backgroundColor || '';
      const transparentBg = !bg || bg === 'transparent' || /rgba\(\s*0,\s*0,\s*0,\s*0\s*\)/.test(bg);
      const hasBorder = (parseFloat(cs.borderTopWidth || '0') || 0) > 0;
      chain.push({
        level: i,
        tag: n.tagName.toLowerCase(),
        w: Math.round(r.width), h: Math.round(r.height),
        x: Math.round(r.x), y: Math.round(r.y),
        textLen: (n.innerText || '').length,
        hasHeading: !!n.querySelector('h1,h2,h3,h4,h5,[role="heading"]'),
        hasButton: !!n.querySelector('button,[role="button"]'),
        hasGraphic: !!n.querySelector('img,canvas,svg'),
        radius: parseFloat(cs.borderTopLeftRadius || '0') || 0,
        bg,
        // A mockup usually has a visible frame (rounded card / background / border / shadow).
        hasFrame: (parseFloat(cs.borderTopLeftRadius || '0') || 0) > 0 || !transparentBg || hasBorder,
        // True when this element adds text but no new visual frame — typical message wrapper.
        isMessageRoot: n === stopEl,
      });
      if (n === stopEl) break;
      n = n.parentElement;
    }
    return chain;
  }

  // Pure (no DOM). chain[0] is the graphic itself.
  // Returns the level to capture, the outcome reason, and why the walk stopped.
  function pickContainer(chain) {
    if (!chain || !chain.length) return { index: 0, reason: 'empty_chain', stop: '', rejected: [] };
    const g = chain[0];
    const gArea = Math.max(1, g.w * g.h);
    let best = 0;
    let stop = 'end_of_chain';
    const rejected = [];
    for (let i = 1; i < chain.length; i++) {
      const c = chain[i];
      const area = c.w * c.h;
      // 1) never expand into the message body
      if (c.isMessageRoot) { rejected.push({ level: i, why: 'message_root' }); stop = 'message_root'; break; }
      // 2) runaway guards: a mockup is not 4x the plot area with a wall of text
      if (area > 4 * gArea && c.textLen > 1500) { rejected.push({ level: i, why: 'too_big' }); stop = 'stopped_too_big'; break; }
      if (c.h > 3 * g.h + 400 && c.textLen > 800) { rejected.push({ level: i, why: 'too_tall' }); stop = 'stopped_too_tall'; break; }
      if (c.w > 2.2 * g.w) { rejected.push({ level: i, why: 'too_wide' }); stop = 'stopped_too_wide'; break; }
      // 3) only accept an ancestor that adds mockup content AND still looks like a card
      const adds = c.hasHeading || c.hasButton || c.textLen > g.textLen + 40;
      const framed = c.hasFrame !== false;   // undefined = unknown → allow (pure descriptors)
      if (adds && framed) best = i;
      else rejected.push({ level: i, why: adds ? 'no_frame' : 'adds_nothing' });
    }
    return { index: best, reason: best > 0 ? 'container_adds_content' : 'graphic_is_block', stop, rejected };
  }

  function collect() {
    const out = [];
    let composerTop = innerHeight;
    const formEl = document.querySelector('form');
    if (formEl) {
      const fr = formEl.getBoundingClientRect();
      if (fr.height > 0 && fr.bottom > innerHeight - 200) composerTop = fr.top;
    }
    for (const turn of document.querySelectorAll('[data-turn-key]')) {
      const key = turn.getAttribute('data-turn-key');
      const bubble = turn.querySelector('[data-user-message-bubble]');
      if (![...turn.querySelectorAll(roleSel)].map(roleOf).includes('assistant')) continue;
      const all = turn.querySelectorAll('img,canvas,iframe,svg,figure,[class*="artifact"],[class*="mockup"]');
      for (const el of all) {
        if (bubble && bubble.contains(el)) continue;          // never the prompt
        if (!isGraphical(el)) continue;
        const r = el.getBoundingClientRect();
        const cs = getComputedStyle(el);
        if (cs.display === 'none' || cs.visibility === 'hidden' || Number(cs.opacity) === 0) continue;

        const chain = chainOf(el, turn);
        const pick = pickContainer(chain);

        // Prefer the widest ancestor that still fits above the composer.
        let idx = pick.index;
        const fits = c => c.y >= 0 && c.y + c.h <= composerTop;
        if (chain[idx] && !fits(chain[idx])) {
          for (let i = idx; i >= 0; i--) { if (chain[i] && fits(chain[i])) { idx = i; break; } }
        }
        const node = chain[idx] || chain[0];

        out.push({
          el,
          tag: el.tagName.toLowerCase(),          // graphic tag: keeps isGraphicalTag() guard
          w: node.w, h: node.h, x: node.x, y: node.y,
          cls: String((el.className || '')).slice(0, 120),
          message_id: key,
          text: (el.innerText || '').replace(/\s+/g, ' ').slice(0, 90),
          // ---- diagnostics for B-IMG.2b container detection ----
          graphic: { w: Math.round(r.width), h: Math.round(r.height) },
          container_tag: node.tag,
          container_level: idx,
          expand_reason: pick.reason,
          rejected_levels: pick.rejected,
          chain: chain.map(c => ({
            level: c.level, tag: c.tag, w: c.w, h: c.h,
            textLen: c.textLen, heading: c.hasHeading, button: c.hasButton,
            message_root: c.isMessageRoot,
          })),
        });
      }
    }
    // A mockup container (div.mockup-card) is also a candidate while its inner chart is too.
    // Keep the INNER graphic: expansion to the mockup is pickContainer's job, and the
    // graphic dimensions stay useful as diagnostics.
    const kept = out.filter(c => !out.some(o => o !== c && o.el && c.el && c.el.contains(o.el)));
    const seen = new Map();
    for (const b of kept) {
      const k = [b.message_id, b.tag, b.w, b.h].join('|');
      if (!seen.has(k)) seen.set(k, b);
    }
    return [...seen.values()].map(({ el, ...rest }) => rest);
  }

  // Pure: no DOM. cands are {tag,w,h,x,y,message_id,cls?}; geo is viewport facts.
  function select(cands, geo) {
    const { composerTop, vw, vh, minArea = 40000 } = geo;
    const limit = Math.min(vh, composerTop);
    // Guard: textual blocks (table/pre/code/blockquote) are never a "visual mockup",
    // regardless of how the caller built the candidate list.
    const graphical = cands.filter(b => isGraphicalTag(b.tag, b.cls));
    const visible = graphical.filter(b =>
      b.w * b.h >= minArea &&
      b.x >= 0 && b.y >= 0 &&
      b.x + b.w <= vw &&
      b.y + b.h <= limit);
    if (!visible.length) {
      const under_composer = graphical.some(b => b.w * b.h >= minArea && b.y + b.h > limit && b.y < limit);
      const offscreen = graphical.some(b => b.w * b.h >= minArea && (b.y + b.h <= 0 || b.y >= limit));
      return { ok: false, reason: under_composer ? 'block_under_composer'
                                  : offscreen ? 'block_outside_view'
                                  : 'no_graphical_mockup' };
    }
    visible.sort((a, b) => b.w * b.h - a.w * a.h);
    const top = visible[0];
    const area = top.w * top.h;
    const rivals = visible.slice(1).filter(b =>
      b.tag === top.tag && b.message_id !== top.message_id &&
      Math.abs(b.w * b.h - area) < 0.10 * area);
    if (rivals.length) return { ok: false, reason: 'ambiguous_block_choice' };
    return { ok: true, block: { ...top, clip: { x: top.x, y: top.y, width: top.w, height: top.h } } };
  }

  function geometry() {
    let composerTop = innerHeight;
    const form = document.querySelector('form');
    if (form) {
      const fr = form.getBoundingClientRect();
      if (fr.height > 0 && fr.bottom > innerHeight - 200) composerTop = fr.top;
    }
    return { composerTop: Math.round(composerTop), vw: innerWidth, vh: innerHeight };
  }

  globalThis.BridgeCapture = {
    collect, select, geometry, isGraphical, pickContainer, chainOf,
    run() {
      const geo = geometry();
      const result = select(collect(), geo);
      return { ...result, geo, state: { hidden: document.hidden, vis: document.visibilityState } };
    },
  };
})();
"""

CAPTURE_WORKER = r"""
// ---- B-IMG.2b: manual visual-block capture (debugger attach → capture → detach) ----
const CAPTURE_DEBUGGER_VERSION = '1.3';

async function captureTabState(tabId) {
  const [row] = await chrome.scripting.executeScript({
    target: { tabId },
    func: () => ({ hidden: document.hidden, vis: document.visibilityState,
                   focus: document.hasFocus(), h: innerHeight, w: innerWidth }),
  });
  return row?.result || {};
}

async function findVisualBlock(tabId) {
  await chrome.scripting.executeScript({ target: { tabId }, files: ['capture_find.js'] });
  const [row] = await chrome.scripting.executeScript({
    target: { tabId },
    func: () => globalThis.BridgeCapture?.run?.() || { ok: false, reason: 'capture_script_missing' },
  });
  return row?.result || { ok: false, reason: 'capture_script_missing' };
}

async function sha256Hex(buf) {
  const digest = await crypto.subtle.digest('SHA-256', buf);
  return [...new Uint8Array(digest)].map(b => b.toString(16).padStart(2, '0')).join('');
}

async function captureCheck({ delayMs = 0 } = {}) {
  const { watch } = await chrome.storage.local.get('watch');
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (!tab) return { ok: false, reason: 'no_active_tab' };
  const pin = BridgeHandoff.pinOf(tab.url || '');
  if (!pin) return { ok: false, reason: 'not_gpt_conversation' };
  if (!watch?.pin || watch.pin !== pin) return { ok: false, reason: 'not_bound_chat' };

  const found = await findVisualBlock(tab.id);
  if (!found.ok) return { ok: false, reason: found.reason, geo: found.geo, state: found.state };

  if (delayMs > 0) await new Promise(r => setTimeout(r, Math.min(delayMs, 15000)));

  // Re-verify geometry right before capture (virtualisation can unmount the turn).
  const again = await findVisualBlock(tab.id);
  if (!again.ok) return { ok: false, reason: 'block_lost_before_capture', detail: again.reason };
  const block = again.block;

  const before = await captureTabState(tab.id);
  let payload = null, error = '';
  try {
    await chrome.debugger.attach({ tabId: tab.id }, CAPTURE_DEBUGGER_VERSION);
    const shot = await chrome.debugger.sendCommand(
      { tabId: tab.id }, 'Page.captureScreenshot',
      { format: 'png', clip: { ...block.clip, scale: 1 }, fromSurface: true });
    payload = shot?.data || '';
  } catch (e) {
    error = String(e?.message || e);
  } finally {
    try { await chrome.debugger.detach({ tabId: tab.id }); } catch (_) {}
  }
  if (!payload) return { ok: false, reason: 'debugger_capture_failed', detail: error };

  const bin = atob(payload);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  const after = await captureTabState(tab.id);
  // PNG: width/height are big-endian uint32 at offsets 16 and 20 of the IHDR chunk.
  const png_size = bytes.length >= 24
    ? [((bytes[16] << 24) | (bytes[17] << 16) | (bytes[18] << 8) | bytes[19]) >>> 0,
       ((bytes[20] << 24) | (bytes[21] << 16) | (bytes[22] << 8) | bytes[23]) >>> 0]
    : [0, 0];
  const result = {
    ok: true,
    tab_id: tab.id,
    pin,
    message_id: block.message_id,
    block,
    geo: again.geo,
    composer_excluded: block.clip.y + block.clip.height <= again.geo.composerTop,
    png_bytes: bytes.length,
    png_size,
    sha256: await sha256Hex(bytes),
    blank_suspected: bytes.length < 2000,
    state_before: before,
    state_after: after,
    captured_in_background: !!before.hidden,
    captured_at_ms: Date.now(),
    data_url: 'data:image/png;base64,' + payload,
  };
  await chrome.storage.session.set({ lastCapture: result });
  return result;
}
// ---- end B-IMG.2b capture ----
"""

# ---- B-IMG.3: marker-bounded capture (independent of the visible area) ----
CAPTURE_MARKERS_WORKER = r"""
// ---- B-IMG.3: capture rectangle between VISUAL_BEGIN:<id> / VISUAL_END:<id> ----
// Bounds come from the author's markers, not from tag guessing. The clip is in absolute
// content coordinates with captureBeyondViewport, so the block does NOT need to be visible.
const CAPTURE3_DEBUGGER_VERSION = '1.3';

async function runMarkers(tabId, markerId) {
  await chrome.scripting.executeScript({ target: { tabId }, files: ['capture_markers.js'] });
  const [row] = await chrome.scripting.executeScript({
    target: { tabId },
    func: (id) => globalThis.BridgeMarkers?.measure?.(id || 'auto') || { ok: false, reason: 'markers_script_missing' },
    args: [markerId || 'auto'],
  });
  return row?.result || { ok: false, reason: 'markers_script_missing' };
}

async function captureMarkerCheck({ delayMs = 0, markerId = 'auto' } = {}) {
  const { watch } = await chrome.storage.local.get('watch');
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (!tab) return { ok: false, reason: 'no_active_tab' };
  const pin = BridgeHandoff.pinOf(tab.url || '');
  if (!pin) return { ok: false, reason: 'not_gpt_conversation' };
  if (!watch?.pin || watch.pin !== pin) return { ok: false, reason: 'not_bound_chat' };

  const measured = await runMarkers(tab.id, markerId);
  if (!measured.ok) return { ...measured, markers_checked: true };

  if (delayMs > 0) await new Promise(r => setTimeout(r, Math.min(delayMs, 15000)));

  // Re-measure right before capture: markers may move while scrolling/streaming.
  const again = await runMarkers(tab.id, measured.id);
  if (!again.ok) return { ok: false, reason: 'markers_lost_before_capture', detail: again.reason };

  const before = await captureTabState(tab.id);

  // The clip may sit inside an inner overflow container, where captureBeyondViewport does
  // not render anything. Scroll it into view inside that container first, remember the
  // original position, and restore it afterwards. No tab activation, no focus change.
  const [scrollRow] = await chrome.scripting.executeScript({
    target: { tabId: tab.id },
    func: (rect, id) => globalThis.BridgeMarkers?.scrollToRect?.(rect, id) || { ok: false, reason: 'scroll_unavailable' },
    args: [again.rect, again.id],
  });
  const scroll = scrollRow?.result || { ok: false, reason: 'scroll_unavailable' };

  // After scrolling, the block lives at viewport coordinates — capture exactly what is drawn.
  const shown = await runMarkers(tab.id, again.id);
  const clipView = shown?.viewport_rect || null;
  const vh = before.h || 900;
  if (!clipView) {
    await chrome.scripting.executeScript({
      target: { tabId: tab.id }, func: (s) => globalThis.BridgeMarkers?.restoreScroll?.(s), args: [scroll.saved || null],
    }).catch(() => {});
    return { ok: false, reason: 'markers_lost_after_scroll', scroll };
  }
  if (clipView.height > vh) {
    await chrome.scripting.executeScript({
      target: { tabId: tab.id }, func: (s) => globalThis.BridgeMarkers?.restoreScroll?.(s), args: [scroll.saved || null],
    }).catch(() => {});
    return { ok: false, reason: 'block_taller_than_viewport',
             detail: `${clipView.height} > ${vh}`, scroll };
  }

  // Hide floating ChatGPT overlays (composer dock, scroll-to-bottom FAB, toasts) so they
  // cannot land inside the clip. Structural rule: fixed/sticky only — normal flow content
  // is never touched, and visibility:hidden does not reflow layout.
  const [hideRow] = await chrome.scripting.executeScript({
    target: { tabId: tab.id },
    func: (vp) => ({ hidden: globalThis.BridgeMarkers?.hideFloating?.(vp) || 0 }),
    args: [clipView],
  });
  const hiddenCount = hideRow?.result?.hidden || 0;

  let payload = null, error = '';
  let lifecycle = '';
  try {
    await chrome.debugger.attach({ tabId: tab.id }, CAPTURE3_DEBUGGER_VERSION);
    // A minimized/background window may have its renderer throttled and produce no frames.
    // Marking the page active is per-tab and does NOT focus the window or switch tabs.
    try {
      await chrome.debugger.sendCommand({ tabId: tab.id }, 'Page.setWebLifecycleState', { state: 'active' });
      lifecycle = 'activated';
    } catch (_) {
      lifecycle = 'unavailable';
    }
    // Viewport clip: the block is on screen now, so no captureBeyondViewport is needed.
    const shot = await chrome.debugger.sendCommand(
      { tabId: tab.id }, 'Page.captureScreenshot',
      { format: 'png', clip: { ...clipView, scale: 1 }, fromSurface: true });
    payload = shot?.data || '';
  } catch (e) {
    error = String(e?.message || e);
  } finally {
    try { await chrome.debugger.detach({ tabId: tab.id }); } catch (_) {}
    await chrome.scripting.executeScript({
      target: { tabId: tab.id },
      func: () => ({ restored: globalThis.BridgeMarkers?.restoreFloating?.() || 0 }),
    }).catch(() => {});
  }
  // Always put the page back where the owner left it.
  const restoreScroll = await chrome.scripting.executeScript({
    target: { tabId: tab.id },
    func: (s) => globalThis.BridgeMarkers?.restoreScroll?.(s) || { restored: false },
    args: [scroll.saved || null],
  }).then(r => r?.[0]?.result || { restored: false }).catch(() => ({ restored: false }));

  if (!payload) return { ok: false, reason: 'debugger_capture_failed', detail: error, lifecycle, scroll };

  const bin = atob(payload);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  const after = await captureTabState(tab.id);
  const png_size = bytes.length >= 24
    ? [((bytes[16] << 24) | (bytes[17] << 16) | (bytes[18] << 8) | bytes[19]) >>> 0,
       ((bytes[20] << 24) | (bytes[21] << 16) | (bytes[22] << 8) | bytes[23]) >>> 0]
    : [0, 0];

  // Do not hand over a truncated/blank image.
  const complete = png_size[0] >= Math.round(clipView.width) - 2
                && png_size[1] >= Math.round(clipView.height) - 2
                && bytes.length > 2000;
  if (!complete) {
    return { ok: false, reason: 'incomplete_png',
             detail: `expected ${Math.round(clipView.width)}x${Math.round(clipView.height)}, got ${png_size.join('x')}`,
             png_bytes: bytes.length, scroll, lifecycle };
  }

  // Content check in the page (canvas is available there): a single-colour frame is not a mockup.
  const dataUrl = 'data:image/png;base64,' + payload;
  const [imgRow] = await chrome.scripting.executeScript({
    target: { tabId: tab.id },
    func: (u) => globalThis.BridgeMarkers?.analysePng?.(u) || { blank: false, error: 'analyser_missing' },
    args: [dataUrl],
  });
  const image = imgRow?.result || {};
  if (image.blank) {
    return { ok: false, reason: 'blank_frame',
             detail: `colors=${image.colors} contrast=${image.contrast} mean=${image.lum_mean}`,
             image, png_bytes: bytes.length, scroll, lifecycle };
  }

  const result = {
    ok: true,
    tab_id: tab.id,
    pin,
    marker_id: again.id,
    clip: clipView,
    scroll,
    scroll_restored: restoreScroll,
    png_size, png_bytes: bytes.length,
    sha256: await sha256Hex(bytes),
    image,
    floating_hidden: hiddenCount,
    lifecycle,
    in_viewport_before: again.rect.y >= 0 && again.rect.y + again.rect.height <= vh,
    state_before: before,
    state_after: after,
    captured_in_background: !!before.hidden,
    captured_at_ms: Date.now(),
    data_url: dataUrl,
  };
  // Save to a predictable folder so the `image:` line can reference a real path.
  result.saved_path = await saveToBridgeFolder(dataUrl, result.sha256);
  await chrome.storage.session.set({ lastMarkerCapture: result });
  return result;
}

// Downloads API keeps the file out of Native Messaging (4 MB frame limit, SQLite TEXT).
// Filename is deterministic (sha-named) and the folder is fixed → path is predictable.
async function saveToBridgeFolder(dataUrl, sha) {
  try {
    const id = await chrome.downloads.download({
      url: dataUrl,
      filename: 'bridge-visual/' + String(sha || '').slice(0, 32) + '.png',
      saveAs: false,
      conflictAction: 'overwrite',
    });
    // Resolve the on-disk path so the popup can show a ready-to-paste `image:` line.
    for (let i = 0; i < 40; i++) {
      const [item] = await chrome.downloads.search({ id });
      if (item && item.state === 'complete' && item.filename) return item.filename;
      if (item && item.state === 'interrupted') return '';
      await new Promise(r => setTimeout(r, 120));
    }
    return '';
  } catch (e) {
    console.debug('Bridge visual save failed', String(e));
    return '';
  }
}
// ---- B-IMG.5: capture the marked block INSIDE the extension (no CDP port, no second Chrome) ----
// The command text carries `visual: <id>`; we capture it here, save the PNG, and hand the
// Bridge only a local path + SHA-256 over the existing Native Messaging transport.
const VISUAL_LINE = /^\s*visual:\s*([A-Za-z0-9_-]{1,64})\s*$/im;

function visualIdFromText(text) {
  const m = VISUAL_LINE.exec(String(text || ''));
  return m ? m[1] : '';
}

async function captureMarkerBlock(tabId, markerId) {
  await chrome.scripting.executeScript({ target: { tabId }, files: ['capture_markers.js'] });
  const measure = async (id) => {
    const [row] = await chrome.scripting.executeScript({
      target: { tabId },
      func: (mid) => globalThis.BridgeMarkers?.measure?.(mid || 'auto') || { ok: false, reason: 'markers_script_missing' },
      args: [id || 'auto'],
    });
    return row?.result || { ok: false, reason: 'markers_script_missing' };
  };

  const measured = await measure(markerId);
  if (!measured.ok) throw Error('visual_' + (measured.reason || 'markers_unavailable'));

  // VERIFIED B-IMG.3 MECHANISM (owner-accepted, works with Chrome minimised):
  // the block usually lives inside an inner scroll container, where captureBeyondViewport
  // renders nothing. Scroll it into view inside that container, capture a VIEWPORT clip,
  // then restore the owner's scroll position. No tab switch, no focus change.
  const [scrollRow] = await chrome.scripting.executeScript({
    target: { tabId },
    func: (rect, id) => globalThis.BridgeMarkers?.scrollToRect?.(rect, id) || { ok: false, reason: 'scroll_unavailable' },
    args: [measured.rect, measured.id || markerId],
  });
  const scroll = scrollRow?.result || { ok: false, reason: 'scroll_unavailable' };
  const saved = scroll.saved || null;
  const restore = () => chrome.scripting.executeScript({
    target: { tabId },
    func: (s) => globalThis.BridgeMarkers?.restoreScroll?.(s) || { restored: false },
    args: [saved],
  }).catch(() => {});

  if (!scroll.ok) {
    await restore();
    throw Error('visual_scroll_failed');
  }

  try {
    const shown = await measure(measured.id || markerId);
    if (!shown.ok) throw Error('visual_markers_lost_after_scroll');
    const rect = shown.viewport_rect || null;
    if (!rect || rect.width < 80 || rect.height < 40) throw Error('visual_bounds_too_small');

    // Hide floating ChatGPT overlays (composer dock, scroll-down FAB, toasts) so they
    // cannot land inside the clip. Structural rule: fixed/sticky only.
    await chrome.scripting.executeScript({
      target: { tabId },
      func: (vp) => ({ hidden: globalThis.BridgeMarkers?.hideFloating?.(vp) || 0 }),
      args: [rect],
    }).catch(() => {});

    let payload = '';
    try {
      await chrome.debugger.attach({ tabId }, CAPTURE3_DEBUGGER_VERSION);
      try {
        await chrome.debugger.sendCommand({ tabId }, 'Page.setWebLifecycleState', { state: 'active' });
      } catch (_) {}
      // Viewport clip: the block is on screen now, so no captureBeyondViewport is needed.
      const shot = await chrome.debugger.sendCommand(
        { tabId }, 'Page.captureScreenshot',
        { format: 'png', clip: { ...rect, scale: 1 }, fromSurface: true });
      payload = shot?.data || '';
    } finally {
      try { await chrome.debugger.detach({ tabId }); } catch (_) {}
      chrome.scripting.executeScript({
        target: { tabId },
        func: () => ({ restored: globalThis.BridgeMarkers?.restoreFloating?.() || 0 }),
      }).catch(() => {});
    }
    if (!payload) throw Error('visual_capture_empty');

    const dataUrl = 'data:image/png;base64,' + payload;
    const [imgRow] = await chrome.scripting.executeScript({
      target: { tabId },
      func: (u) => globalThis.BridgeMarkers?.analysePng?.(u) || { blank: false },
      args: [dataUrl],
    });
    if (imgRow?.result?.blank) throw Error('visual_blank_frame');

    const bin = atob(payload);
    const bytes = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
    const sha = await sha256Hex(bytes);
    const path = await saveToBridgeFolder(dataUrl, sha);
    if (!path) throw Error('visual_save_failed');
    return { path, sha, bytes: bytes.length, marker_id: shown.id || markerId };
  } finally {
    await restore();
  }
}
// ---- end B-IMG.5 extension capture ----
// ---- end B-IMG.3 markers ----
"""

POPUP_HTML_EXTRA = """
<h3 style="margin-top:14px">Захват визуального блока</h3>
<p style="font-size:11px;color:#7a8a99;margin:0 0 6px">Только привязанный чат · только графический макет (не таблица) · debugger включается и сразу отключается.</p>
<button id="capBind" style="background:#243b4a">🔗 Привязать этот чат (тест, без Bridge)</button>
<p style="font-size:11px;color:#7a8a99;margin:0 0 6px">Тестовая сборка имеет другой extension id, поэтому native-host её не примет. Эта кнопка только записывает pin текущего чата локально.</p>
<button id="cap">📷 Проверить захват</button>
<input id="capDelay" type="number" min="0" max="15" value="0" style="width:100%;padding:6px;margin:2px 0 6px;background:#0f1214;color:#eee;border:1px solid #2a333a;border-radius:6px">
<p style="font-size:11px;color:#7a8a99;margin:0 0 6px">Задержка, сек — для проверки неактивной вкладки: нажми, затем переключись на другую вкладку.</p>
<div id="capOut" style="font:11px ui-monospace,monospace;color:#9fb3c8;word-break:break-word"></div>
<img id="capImg" style="display:none;max-width:100%;border:1px solid #2a333a;border-radius:6px;margin-top:6px">
<a id="capDl" style="display:none;color:#7dffb3;font-size:11px" download="bridge-visual-block.png">Скачать PNG</a>

<h3 style="margin-top:16px">Захват по маркерам (B-IMG.3)</h3>
<p style="font-size:11px;color:#7a8a99;margin:0 0 6px">Ищет прямоугольник между <code>VISUAL_BEGIN:&lt;id&gt;</code> и <code>VISUAL_END:&lt;id&gt;</code>. Работает вне видимой области, без прокрутки.</p>
<input id="cap2Id" placeholder="id (пусто = auto)" style="width:100%;padding:6px;margin:2px 0 6px;background:#0f1214;color:#eee;border:1px solid #2a333a;border-radius:6px">
<button id="cap2" style="background:#243b4a">🎯 Захватить по маркерам</button>
<div id="cap2Out" style="font:11px ui-monospace,monospace;color:#9fb3c8;word-break:break-word"></div>
<img id="cap2Img" style="display:none;max-width:100%;border:1px solid #2a333a;border-radius:6px;margin-top:6px">
<a id="cap2Dl" style="display:none;color:#7dffb3;font-size:11px" download="bridge-marker-block.png">Скачать PNG</a>
"""

POPUP_JS_EXTRA = r"""
// ---- B-IMG.2b: manual capture check ----
const capOut = document.getElementById('capOut');
const capImg = document.getElementById('capImg');
const capDl = document.getElementById('capDl');
const capBtn = document.getElementById('cap');
const capDelay = document.getElementById('capDelay');

function renderCapture(res) {
  if (!res) return;
  if (!res.ok) {
    capOut.textContent = 'Отказ: ' + (res.reason || 'unknown') + (res.detail ? ' · ' + res.detail : '');
    if (res.block?.chain?.length) {
      capOut.textContent += '\n— родители —\n' + res.block.chain
        .map(c => 'L' + c.level + ' ' + c.tag + ' ' + c.w + '×' + c.h + (c.message_root ? ' [MSG]' : ''))
        .join('\n');
    }
    capImg.style.display = 'none';
    capDl.style.display = 'none';
    return;
  }
  capOut.textContent = [
    'OK · ' + (res.container_tag || res.block?.tag || '?') + ' ' + (res.block?.w || 0) + '×' + (res.block?.h || 0),
    'graphic ' + (res.block?.graphic?.w || '?') + '×' + (res.block?.graphic?.h || '?'),
    'level=' + (res.block?.container_level ?? '?') + ' · ' + (res.block?.expand_reason || '?'),
    'msg ' + String(res.message_id || '').slice(0, 8),
    res.png_bytes + ' B · sha ' + String(res.sha256 || '').slice(0, 12),
    'composer_excluded=' + res.composer_excluded,
    'background=' + res.captured_in_background,
    res.blank_suspected ? 'ВНИМАНИЕ: кадр подозрительно пустой' : '',
  ].filter(Boolean).join('\n');
  if (res.block?.chain?.length) {
    capOut.textContent += '\n— родители —\n' + res.block.chain
      .map(c => 'L' + c.level + ' ' + c.tag + ' ' + c.w + '×' + c.h +
                (c.heading ? ' H' : '') + (c.button ? ' B' : '') +
                (c.message_root ? ' [MSG]' : '') + ' t=' + c.textLen)
      .join('\n');
  }
  capImg.src = res.data_url;
  capImg.style.display = 'block';
  capDl.href = res.data_url;
  capDl.style.display = 'inline';
}

document.getElementById('capBind').onclick = async () => {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  const pin = BridgeHandoff.pinOf(tab?.url || '');
  if (!pin) { capOut.textContent = 'Откройте нужный чат ChatGPT и повторите.'; return; }
  // executeScript + debugger need access to this origin; request it from this user gesture.
  try { await chrome.permissions.request({ origins: ['https://chatgpt.com/*'] }); } catch (_) {}
  const granted = await chrome.permissions.contains({ origins: ['https://chatgpt.com/*'] });
  if (!granted) { capOut.textContent = 'Доступ к chatgpt.com не выдан — захват не сработает.'; return; }
  await chrome.storage.local.set({ watch: { pin, enabled: false } });
  capOut.textContent = 'Привязано локально: ' + pin;
};

chrome.storage.session.get('lastCapture').then(({ lastCapture }) => renderCapture(lastCapture));

capBtn.onclick = async () => {
  const delayMs = Math.max(0, Math.min(15000, (Number(capDelay.value) || 0) * 1000));
  capOut.textContent = delayMs ? 'Жду ' + (delayMs / 1000) + ' с… переключитесь на другую вкладку' : 'Захватываю…';
  const res = await chrome.runtime.sendMessage({ kind: 'capture_check', delayMs })
    .catch(e => ({ ok: false, reason: 'popup_channel_closed', detail: String(e?.message || e) }));
  renderCapture(res);
};

// ---- B-IMG.3: marker-bounded capture ----
const cap2Out = document.getElementById('cap2Out');
const cap2Img = document.getElementById('cap2Img');
const cap2Dl = document.getElementById('cap2Dl');

function renderMarker(res) {
  if (!res) return;
  if (!res.ok) {
    cap2Out.textContent = 'Отказ: ' + (res.reason || 'unknown') + (res.detail ? ' · ' + res.detail : '');
    if (res.scroll?.scroll_mode) cap2Out.textContent += '\nscroll=' + res.scroll.scroll_mode;
    cap2Img.style.display = 'none';
    cap2Dl.style.display = 'none';
    return;
  }
  cap2Out.textContent = [
    'OK · маркер ' + res.marker_id,
    'clip ' + res.clip.width + '×' + res.clip.height + ' @ y=' + res.clip.y,
    'png ' + res.png_size.join('×') + ' · ' + res.png_bytes + ' B',
    'sha ' + String(res.sha256 || '').slice(0, 12),
    'цветов=' + (res.image?.colors ?? '?') + ' · контраст=' + (res.image?.contrast ?? '?') +
      ' · яркость=' + (res.image?.lum_mean ?? '?'),
    'floating_hidden=' + res.floating_hidden,
    'inside_viewport=' + res.in_viewport_before,
    'scroll=' + (res.scroll?.scroll_mode || '?') + ' · restored=' + (res.scroll_restored?.restored ?? '?'),
    'background=' + res.captured_in_background,
    res.saved_path ? 'ПУТЬ: ' + res.saved_path : 'ПУТЬ: не сохранён (downloads)',
    res.saved_path ? 'image: ' + res.saved_path : '',
  ].filter(Boolean).join('\n');
  cap2Img.src = res.data_url;
  cap2Img.style.display = 'block';
  cap2Dl.href = res.data_url;
  cap2Dl.style.display = 'inline';
}

document.getElementById('cap2').onclick = async () => {
  const delayMs = Math.max(0, Math.min(15000, (Number(capDelay.value) || 0) * 1000));
  const markerId = document.getElementById('cap2Id').value.trim() || 'auto';
  cap2Out.textContent = delayMs ? 'Жду ' + (delayMs / 1000) + ' с…' : 'Захватываю по маркерам…';
  const res = await chrome.runtime.sendMessage({ kind: 'capture_markers', delayMs, markerId })
    .catch(e => ({ ok: false, reason: 'popup_channel_closed', detail: String(e?.message || e) }));
  renderMarker(res);
};

chrome.storage.session.get('lastMarkerCapture').then(({ lastMarkerCapture }) => renderMarker(lastMarkerCapture));
"""


def patch_worker(text: str) -> str:
    anchor = ("chrome.runtime.onMessage.addListener((message,sender,reply)=>{\n")
    if CAPTURE_WORKER.strip() not in text:
        # add capture module before the message listener
        idx = text.index(anchor)
        text = text[:idx] + CAPTURE_WORKER + "\n" + text[idx:]
    if CAPTURE_MARKERS_WORKER.strip() not in text:
        idx = text.index(anchor)
        text = text[:idx] + CAPTURE_MARKERS_WORKER + "\n" + text[idx:]
    branch = (
        "  if(sender.id===chrome.runtime.id && !sender.tab &&\n"
        "     sender.url===chrome.runtime.getURL('popup.html') && message?.kind==='capture_check'){\n"
        "    captureCheck(message).then(reply,e=>reply({ok:false,reason:'capture_error',"
        "detail:String(e?.message||e)}));\n"
        "    return true;\n"
        "  }\n"
        "  if(sender.id===chrome.runtime.id && !sender.tab &&\n"
        "     sender.url===chrome.runtime.getURL('popup.html') && message?.kind==='capture_markers'){\n"
        "    captureMarkerCheck(message).then(reply,e=>reply({ok:false,reason:'capture_error',"
        "detail:String(e?.message||e)}));\n"
        "    return true;\n"
        "  }\n"
    )
    if "message?.kind==='capture_markers'" not in text:
        idx = text.index(anchor) + len(anchor)
        text = text[:idx] + branch + text[idx:]
    text = patch_candidate_visual(text)
    return text


CANDIDATE_SEND = """    candidateStage='capture_native_error';
    const result=await native({kind:'candidate',lease:session.lease,document_id:sender.documentId,
      ...event,sha256:sha,detected_at_ms:Date.now(),...bindingStamp(session),
      ...(isolated?{tab_id:sender.tab.id}:{})},signal);"""

CANDIDATE_SEND_VISUAL = """    candidateStage='capture_native_error';
    // B-IMG.5: `visual: <id>` → capture the marked block here, pass only path+sha to the Bridge.
    // A declared visual that fails aborts the command; it never degrades to a text-only task.
    let visual = null;
    const wantVisual = visualIdFromText(event.text);
    if (wantVisual) {
      candidateStage='capture_visual_error';
      audit('visual','visual_requested',{response_id:event.response_id});
      const mark = await captureMarkerBlock(sender.tab.id, wantVisual);
      visual = {visual_path: mark.path, visual_sha256: mark.sha};
      await setStatus('Макет снят · ' + mark.marker_id + ' · ' + mark.bytes + ' B');
    }
    candidateStage='capture_native_error';
    const result=await native({kind:'candidate',lease:session.lease,document_id:sender.documentId,
      ...event,...(visual||{}),sha256:sha,detected_at_ms:Date.now(),...bindingStamp(session),
      ...(isolated?{tab_id:sender.tab.id}:{})},signal);"""


def patch_candidate_visual(text: str) -> str:
    """Route the candidate send through the in-extension visual capture."""
    if 'const wantVisual = visualIdFromText(event.text);' in text:
        return text
    if CANDIDATE_SEND not in text:
        raise SystemExit('build: candidate send anchor not found — worker.js changed')
    return text.replace(CANDIDATE_SEND, CANDIDATE_SEND_VISUAL)


def patch_popup_html(text: str) -> str:
    if 'id="cap"' in text:
        return text
    marker = '<ol id="diag"></ol>'
    text = text.replace(marker, POPUP_HTML_EXTRA + marker)
    # popup.js relies on BridgeHandoff.pinOf for the local test binding
    if 'core.js' not in text:
        text = text.replace('<script src="popup.js"></script>',
                            '<script src="core.js"></script><script src="popup.js"></script>')
    return text


def patch_popup_js(text: str) -> str:
    if "capture_check" in text:
        return text
    return text + "\n" + POPUP_JS_EXTRA


def expected_files() -> dict[str, bytes]:
    files = {item.name: item.read_bytes() for item in SRC.iterdir() if item.is_file()}
    for name in ("core.js", "content.js", "return_dom.js", "return_model.js",
                 "return_attachment_chooser.js", "worker.js", "manifest.json", "popup.html", "popup.js"):
        if name not in files:
            raise ValueError(f"source file missing: {name}")

    def source(name: str) -> str:
        return files[name].decode("utf-8").replace("\r\n", "\n")

    def function_source(file: str, function: str, invocation: str = ")();") -> str:
        text = source(file).strip()
        start = text.find(f"(function {function}(")
        if start < 0 or not text.endswith("}" + invocation):
            raise ValueError(f"{file}: expected the named runtime function")
        # Match Function.toString() in the extension and the line-ending normalization it applies.
        return text[start + 1:-len(invocation)]

    if "return_attachment_chooser" not in source("return_dom.js") or "attachment_input_missing" in source("return_dom.js"):
        raise ValueError("return_dom.js: B-IMG.8.1 chooser required")
    # B-IMG.9.6: ownership of the card gates Send; upload progress must not.
    # Without this guard a silent revert would rebuild "successfully" and reintroduce
    # the live insert_attachment_not_ready failure.
    return_dom = source("return_dom.js")
    for marker in ("const owned=own.length===names.length;", "const uploading=own.some(",
                   "if(!state.owned)", "attachment_ownership_unconfirmed",
                   "if(state.owned && settled) return '';"):
        if marker not in return_dom:
            raise ValueError(f"return_dom.js: B-IMG.9.6 ownership contract missing: {marker}")
    for stale in ("if(!state.ready) return", "if(!state?.ready || idleBlocker(live,state.own))",
                  "if(state.ready && settled) return '';"):
        if stale in return_dom:
            raise ValueError(f"return_dom.js: B-IMG.9.6 upload progress still gates: {stale}")
    worker = patch_worker(source("worker.js"))
    for marker in ("return_attachment_chooser.js", "prepareReturnAttachment", "return_chunk",
                   "captureMarkerBlock", "capture_check", "stopObservation"):
        if marker not in worker:
            raise ValueError(f"worker.js: missing {marker}")

    manifest = json.loads(source("manifest.json"))
    perms = list(manifest.get("permissions") or [])
    for extra in ("debugger", "downloads"):
        if extra not in perms:
            perms.append(extra)
    manifest["permissions"] = perms
    manifest["version"] = "0.2.6"
    manifest["name"] = "Bridge — test capture (B-IMG.2b)"
    # Keep Chrome's existing path-derived ID for the unpacked test extension.
    manifest.pop("key", None)
    build = hashlib.sha256("\0".join(function_source(*entry) for entry in (
        ("core.js", "bridgeCore", ")(globalThis);"), ("return_dom.js", "bridgeReturn"), ("content.js", "bridgeContent"),
    )).encode("utf-8")).hexdigest()
    build_info = dict(version=manifest["version"], build=build, source_files={
        name: hashlib.sha256(files[name]).hexdigest()
        for name in ("core.js", "content.js", "return_dom.js", "worker.js", "return_attachment_chooser.js",
                     "capture_trace.js")
    })
    files["build-info.json"] = (json.dumps(build_info, indent=2) + "\n").encode("utf-8")
    files["manifest.json"] = (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    files["capture_find.js"] = CAPTURE_FIND.encode("utf-8")
    files["capture_markers.js"] = (ROOT / "bridge" / "visual" / "capture_markers.js").read_bytes()
    files["worker.js"] = worker.encode("utf-8")
    files["popup.html"] = patch_popup_html(source("popup.html")).encode("utf-8")
    files["popup.js"] = patch_popup_js(source("popup.js")).encode("utf-8")
    return files


def assemble(output: Path) -> None:
    for name, content in expected_files().items():
        (output / name).write_bytes(content)


def verify(output: Path) -> None:
    expected = expected_files()
    actual = {item.name: item for item in output.iterdir()} if output.is_dir() else {}
    problems = [f"unexpected: {name}" for name in sorted(actual.keys() - expected.keys())]
    for name, content in sorted(expected.items()):
        file = actual.get(name)
        if file is None or not file.is_file() or file.is_symlink():
            problems.append(f"missing regular file: {name}")
        elif file.read_bytes() != content:
            problems.append(f"differs from expected build: {name}")
    if problems:
        raise ValueError("\n".join(problems))


def install() -> Path | None:
    if DST.parent.resolve() != DST.parent or DST.resolve() != DST:
        raise ValueError("test build path resolves outside the expected directory")
    if DST.exists() and not DST.is_dir():
        raise ValueError("test build path is not a directory")
    # RELEASE.3: a fresh clone has no work/ tree, so create the output parent.
    DST.parent.mkdir(parents=True, exist_ok=True)
    backup = None
    candidate = DST.with_name(f".extension-stage-{uuid.uuid4().hex}")
    candidate.mkdir()  # Inherit the parent ACL when Chrome loads the published directory.
    assemble(candidate)
    verify(candidate)
    if DST.exists():
        backup = DST.with_name(f"{DST.name}.previous-{uuid.uuid4().hex}")
        DST.rename(backup)
    try:
        candidate.rename(DST)
    except OSError:
        if backup is not None:
            backup.rename(DST)
        raise
    return backup


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="compare installed output without writing files")
    args = parser.parse_args()
    try:
        if not args.check:
            backup = install()
            print("built", DST)
            if backup:
                print("previous build", backup)
        verify(DST)
        print("verified", DST)
    except (OSError, ValueError) as error:
        parser.exit(1, f"build verification failed:\n{error}\n")


if __name__ == "__main__":
    main()
