chrome.runtime.onMessage.addListener((message, sender, reply) => {
  if (!sender.tab || sender.frameId !== 0) {
    reply({ok: false, error: 'not_top_frame'});
    return;
  }
  reply({
    ok: true,
    tabId: sender.tab.id,
    documentId: sender.documentId || null,
    documentLifecycle: sender.documentLifecycle || null,
    url: sender.url || sender.tab.url || null,
    frameId: sender.frameId,
  });
});
