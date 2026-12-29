(function () {
  function pinOf(url) {
    try {
      const u = new URL(url);
      const match = u.pathname.match(/^(?:\/g\/g-p-[A-Za-z0-9_-]+)?\/c\/([0-9a-fA-F-]{36})\/?$/);
      return match ? match[1].toLowerCase() : null;
    } catch (_) {
      return null;
    }
  }
  function report(extra) {
    chrome.runtime.sendMessage({kind: 'identity'}, (identity) => {
      const body = Object.assign({
        href: location.href,
        pin: pinOf(location.href),
        visibility: document.visibilityState,
        title: document.title,
      }, identity || {ok: false}, extra || {});
      fetch('/report', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify(body),
      }).catch(() => {});
    });
  }
  report({event: 'load'});
  window.addEventListener('popstate', () => report({event: 'popstate'}));
  document.addEventListener('click', (event) => {
    if (event.target && event.target.id === 'spa') {
      const next = document.body.dataset.next;
      if (!next) return;
      history.pushState({probe: true}, '', next);
      report({event: 'spa'});
    }
  }, true);
})();
