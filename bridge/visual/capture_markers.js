// B-IMG.3 — page-side marker geometry (pure logic + DOM walk).
// Captures the rectangle BETWEEN text markers VISUAL_BEGIN:<id> ... VISUAL_END:<id>.
// Deliberately does NOT guess the mockup by tags: only the author's markers define bounds.
(function () {
  const BEGIN = /VISUAL_BEGIN:([A-Za-z0-9_-]{1,64})/;
  const END = /VISUAL_END:([A-Za-z0-9_-]{1,64})/;

  // ---- pure: pick the id whose markers are unique and correctly ordered ----
  // found: [{kind:'begin'|'end', id, order}] in document order.
  function resolveId(found) {
    const ids = new Map();
    for (const m of found) {
      const rec = ids.get(m.id) || { begin: [], end: [] };
      rec[m.kind].push(m.order);
      ids.set(m.id, rec);
    }
    const usable = [];
    for (const [id, rec] of ids) {
      if (rec.begin.length === 1 && rec.end.length === 1 && rec.begin[0] < rec.end[0]) {
        usable.push({ id, begin: rec.begin[0], end: rec.end[0] });
      }
    }
    if (!usable.length) {
      const dup = [...ids].filter(([, r]) => r.begin.length > 1 || r.end.length > 1).map(([i]) => i);
      return { ok: false, reason: dup.length ? 'marker_duplicate' : 'marker_missing' };
    }
    if (usable.length > 1) return { ok: false, reason: 'marker_ambiguous', ids: usable.map(u => u.id) };
    return { ok: true, ...usable[0] };
  }

  // ---- pure: union of begin/end rects, with the text column width ----
  function boundsFor(beginRect, endRect, column) {
    if (!beginRect || !endRect) return null;
    const top = Math.min(beginRect.y, endRect.y);
    const bottom = Math.max(beginRect.y + beginRect.height, endRect.y + endRect.height);
    // Horizontal span is the text column, not the marker text itself.
    const left = column ? column.x : Math.min(beginRect.x, endRect.x);
    const right = column ? column.x + column.width : Math.max(beginRect.x + beginRect.width, endRect.x + endRect.width);
    const rect = { x: Math.round(left), y: Math.round(top),
                   width: Math.round(right - left), height: Math.round(bottom - top) };
    if (rect.width < 80 || rect.height < 40) return null;
    return rect;
  }

  // ---- DOM: viewport rect -> absolute content coords (inner scrollers included) ----
  function absRect(r) {
    let sx = window.scrollX || 0, sy = window.scrollY || 0;
    return { x: r.left + sx, y: r.top + sy, width: r.width, height: r.height };
  }

  // Overlap test between a viewport-space rect and a fixed/sticky element.
  function overlapsViewport(r, vp) {
    if (!vp) return true;
    return r.left < vp.x + vp.width && r.right > vp.x
        && r.top < vp.y + vp.height && r.bottom > vp.y;
  }

  function absRectDeep(el) {
    const r = el.getBoundingClientRect();
    let sleft = window.scrollX || 0, stop = window.scrollY || 0;
    let n = el.parentElement;
    while (n && n !== document.documentElement) {
      const cs = getComputedStyle(n);
      if (/(auto|scroll)/.test(cs.overflowY) && n.scrollTop) stop += n.scrollTop;
      if (/(auto|scroll)/.test(cs.overflowX) && n.scrollLeft) sleft += n.scrollLeft;
      n = n.parentElement;
    }
    return { x: r.left + sleft, y: r.top + stop, width: r.width, height: r.height };
  }

  function textNodes(root, limit = 20000) {
    const out = [];
    const w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    let n, i = 0;
    while ((n = w.nextNode()) && i++ < limit) {
      if (n.nodeValue && n.nodeValue.length < 400) out.push(n);
    }
    return out;
  }

  function findMarkers(root) {
    const found = [];
    const nodes = textNodes(root || document.body);
    let order = 0;
    for (const node of nodes) {
      const text = node.nodeValue || '';
      let m;
      if ((m = BEGIN.exec(text))) found.push({ kind: 'begin', id: m[1], order: order++, node });
      else if ((m = END.exec(text))) found.push({ kind: 'end', id: m[1], order: order++, node });
    }
    return found;
  }

  // ---- DOM: hide floating overlays (composer dock, scroll-to-bottom FAB, toasts) ----
  // Structural rule only: position:fixed/sticky AND overlapping the clip.
  // Pass a VIEWPORT-space rect (fixed elements are laid out against the viewport).
  // Text-column content is never fixed, so normal layout is untouched;
  // visibility:hidden does not reflow, and everything is restored right after capture.
  function hideFloating(viewportRect) {
    const hidden = [];
    // A clip that does not intersect the viewport has no predictable projection of
    // position:fixed elements, so in that case ALL fixed/sticky overlays are hidden.
    const vpVisible = viewportRect
      && viewportRect.y < (window.innerHeight || 0)
      && viewportRect.y + viewportRect.height > 0;
    // ChatGPT's scroll-down arrow is often position:absolute inside a relative wrapper,
    // so `position` alone misses it. Recognise it by role/label as a second, additive rule.
    const floatingLabel = /^(scroll to bottom|scroll down|прокрутить вниз|вниз к последнему)$/i;
    for (const el of document.querySelectorAll('body *')) {
      const cs = getComputedStyle(el);
      const positioned = cs.position === 'fixed' || cs.position === 'sticky';
      const aria = (el.getAttribute('aria-label') || '').trim();
      const isFab = floatingLabel.test(aria)
        || el.getAttribute('data-testid') === 'scroll-to-bottom-button'
        || el.getAttribute('data-testid') === 'scroll-down-button';
      if (!positioned && !isFab) continue;
      if (cs.visibility === 'hidden' || Number(cs.opacity) === 0) continue;
      if (el === document.body || el === document.documentElement) continue;
      // A recognised FAB counts as floating only if it actually overlaps the clip.
      if (vpVisible && viewportRect && !overlapsViewport(el.getBoundingClientRect(), viewportRect)) continue;
      hidden.push(el);
      el.setAttribute('data-bimg3-hidden', el.getAttribute('style') || '');
      el.style.setProperty('visibility', 'hidden', 'important');
    }
    return hidden.length;
  }

  function restoreFloating() {
    const mark = document.querySelectorAll('[data-bimg3-hidden]');
    for (const el of mark) {
      const prev = el.getAttribute('data-bimg3-hidden');
      el.removeAttribute('data-bimg3-hidden');
      if (prev) el.setAttribute('style', prev); else el.removeAttribute('style');
    }
    return mark.length;
  }

  function columnOf(el) {
    // widest ancestor that still contains only this turn's content
    let best = null, n = el;
    for (let i = 0; i < 10 && n && n !== document.body; i++) {
      const r = n.getBoundingClientRect();
      if (r.width >= 240 && r.width <= 1600) best = { x: r.left, width: r.width };
      n = n.parentElement;
    }
    return best;
  }

  // ---- auto-scroll: a clip inside an inner scroller must be brought into view ----
  // Page.captureScreenshot does NOT render content clipped by an inner overflow container,
  // so an absolute clip far below the scroll position captures an empty region.
  function scrollToRect(rect, id) {
    const root = document.querySelector('main') || document.body;
    const nodes = findMarkers(root);
    const beginNode = nodes.find(m => m.kind === 'begin' && m.id === id);
    if (!beginNode) return { ok: false, reason: 'marker_missing' };

    // nearest scrollable ancestor of the BEGIN marker
    let sc = (beginNode.node.parentElement || beginNode.node).parentElement, scroller = null;
    while (sc && sc !== document.body) {
      const cs = getComputedStyle(sc);
      if (/(auto|scroll)/.test(cs.overflowY) && sc.scrollHeight > sc.clientHeight + 40) { scroller = sc; break; }
      sc = sc.parentElement;
    }
    const saved = {
      windowY: Math.round(window.scrollY || 0),
      containerY: scroller ? Math.round(scroller.scrollTop) : null,
      scrollerTag: scroller ? scroller.tagName.toLowerCase() : null,
    };

    const vh = window.innerHeight || 0;
    if (scroller) {
      // Put the block top 8px below the scroller's viewport top.
      // rect.y is absolute content coords (includes every ancestor scrollTop), so the
      // target offset must NOT add the current scrollTop again.
      const cur = scroller.getBoundingClientRect();
      const target = computeScrollTarget(rect, {
        scrollerTop: cur.top, windowY: saved.windowY, scrollHeight: scroller.scrollHeight,
      });
      scroller.scrollTop = target;
    } else {
      window.scrollTo({ top: Math.max(0, rect.y - 16), behavior: 'instant' });
    }
    return { ok: true, saved, scroll_mode: scroller ? 'container' : 'window' };
  }

  // Pure: absolute rect + scroller geometry -> scrollTop that puts the block near the top.
  function computeScrollTarget(rect, env) {
    const { scrollerTop, windowY, scrollHeight } = env;
    const target = rect.y - (windowY || 0) - scrollerTop - 8;
    return Math.max(0, Math.min(Math.round(target), Math.max(0, scrollHeight)));
  }

  function restoreScroll(saved) {
    if (!saved) return { restored: false };
    let ok = true;
    if (typeof saved.windowY === 'number') {
      window.scrollTo({ top: saved.windowY, behavior: 'instant' });
      ok = Math.abs(Math.round(window.scrollY) - saved.windowY) <= 2;
    }
    if (saved.containerY !== null && saved.containerY !== undefined) {
      const root = document.querySelector('main') || document.body;
      let sc = root, scroller = null;
      const begin = findMarkers(root).find(m => m.kind === 'begin');
      if (begin) {
        sc = (begin.node.parentElement || begin.node).parentElement;
        while (sc && sc !== document.body) {
          const cs = getComputedStyle(sc);
          if (/(auto|scroll)/.test(cs.overflowY) && sc.scrollHeight > sc.clientHeight + 40) { scroller = sc; break; }
          sc = sc.parentElement;
        }
      }
      if (scroller) {
        scroller.scrollTop = saved.containerY;
        ok = ok && Math.abs(Math.round(scroller.scrollTop) - saved.containerY) <= 2;
      }
    }
    return { restored: ok };
  }

  // ---- is the captured image blank / single-colour? ----
  // Runs in the page (canvas is available there). Downscales first: cheap and tolerant.
  async function analysePng(dataUrl) {
    try {
      const img = new Image();
      const loaded = new Promise((res, rej) => {
        img.onload = res; img.onerror = () => rej(new Error('decode_failed'));
      });
      img.src = dataUrl;
      await loaded;
      const w = Math.max(1, Math.min(64, img.naturalWidth));
      const h = Math.max(1, Math.min(64, img.naturalHeight));
      const c = document.createElement('canvas');
      c.width = w; c.height = h;
      const ctx = c.getContext('2d', { willReadFrequently: true });
      ctx.drawImage(img, 0, 0, w, h);
      const px = ctx.getImageData(0, 0, w, h).data;
      const seen = new Set();
      let min = 255, max = 0, sum = 0, n = 0;
      for (let i = 0; i < px.length; i += 4) {
        const r = px[i], g = px[i + 1], b = px[i + 2];
        seen.add((r >> 3) << 10 | (g >> 3) << 5 | (b >> 3));
        const lum = (r * 299 + g * 587 + b * 114) / 1000;
        if (lum < min) min = lum;
        if (lum > max) max = lum;
        sum += lum; n++;
      }
      const mean = sum / Math.max(1, n);
      return {
        colors: seen.size,
        lum_min: Math.round(min), lum_max: Math.round(max), lum_mean: Math.round(mean),
        contrast: Math.round(max - min),
        blank: seen.size <= 2 || (max - min) < 8,
      };
    } catch (e) {
      return { blank: false, error: String(e?.message || e) };
    }
  }

  function measure(idOrAuto) {
    const root = document.querySelector('main') || document.body;
    const nodes = findMarkers(root);
    let pick;
    if (idOrAuto && idOrAuto !== 'auto') {
      const begin = nodes.filter(m => m.kind === 'begin' && m.id === idOrAuto);
      const end = nodes.filter(m => m.kind === 'end' && m.id === idOrAuto);
      pick = (begin.length === 1 && end.length === 1 && begin[0].order < end[0].order)
        ? { ok: true, id: idOrAuto } : { ok: false, reason: 'marker_missing' };
    } else {
      pick = resolveId(nodes);
    }
    if (!pick.ok) return { ...pick, markers: nodes.length };

    const beginNode = nodes.find(m => m.kind === 'begin' && m.id === pick.id);
    const endNode = nodes.find(m => m.kind === 'end' && m.id === pick.id);
    if (!beginNode || !endNode) return { ok: false, reason: 'marker_missing', markers: nodes.length };

    const begin = absRectDeep(beginNode.node.parentElement || beginNode.node);
    const end = absRectDeep(endNode.node.parentElement || endNode.node);
    const column = columnOf(beginNode.node.parentElement || beginNode.node);
    const rect = boundsFor(begin, end, column);
    if (!rect) return { ok: false, reason: 'bounds_too_small', begin, end };

    // Same span in VIEWPORT coordinates — needed to test overlap with position:fixed
    // elements, which are laid out against the viewport, not the content box.
    const vb = (beginNode.node.parentElement || beginNode.node).getBoundingClientRect();
    const ve = (endNode.node.parentElement || endNode.node).getBoundingClientRect();
    const viewport_rect = boundsFor(
      { x: vb.left, y: vb.top, width: vb.width, height: vb.height },
      { x: ve.left, y: ve.top, width: ve.width, height: ve.height },
      column,
    );

    const keepRoot = beginNode.node.parentElement;
    return {
      ok: true, id: pick.id, rect, viewport_rect, column,
      marker_rects: { begin, end },
      viewport: { w: window.innerWidth, h: window.innerHeight,
                  scrollY: Math.round(window.scrollY), hidden: document.hidden },
    };
  }

  globalThis.BridgeMarkers = { resolveId, boundsFor, measure, hideFloating, restoreFloating, findMarkers,
                               scrollToRect, restoreScroll, analysePng, overlapsViewport, computeScrollTarget };
})();
