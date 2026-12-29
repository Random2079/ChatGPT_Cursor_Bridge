/* Metadata only. Delivery of trace batches is independent of the command queue. */
function createCaptureTrace(storage, transmit, now = Date.now) {
  const key = 'captureTracePending';
  const cap = 512, batchSize = 32, retention = 14 * 24 * 60 * 60 * 1000;
  const stages = new Set('source decision candidate transfer visual native inbox'.split(' '));
  const reasons = new Set((
    'detected baseline_seeded source_verified source_rejected document_changed ' +
    'snapshot_unproven page_not_ready conversation_surface_ambiguous conversation_surface_missing ' +
    'conversation_scope_ambiguous conversation_scope_pin_mismatch message_pin_mismatch ' +
    'composer_missing composer_ambiguous message_id_missing message_id_duplicate message_id_ambiguous ' +
    'message_content_missing message_content_ambiguous assistant_state_missing no_turns ' +
    'generation_active not_at_latest pin_mismatch not_selected not_gpt_conversation ' +
    'baseline_or_DOM_unproven identity_or_order_unproven streaming state_pending stabilizing ' +
    'stabilizing_wait no_streaming_seen is_baseline_anchor marker_missing marker_incomplete ' +
    'marker_ambiguous marker_invalid anchor_unset emitted candidate_received capture_worker_rejected ' +
    'capture_native_error capture_native_rejected capture_visual_error capture_inbox_written ' +
    'candidate_forwarded visual_requested visual_ready visual_marker_missing visual_marker_ambiguous ' +
    'visual_required visual_sha_without_path invalid_visual_path invalid_visual_sha ' +
    'digest_mismatch timestamp_unproven unexpected_fields incomplete_or_invalid_command ' +
    'native_timeout native_channel_closed native_reply_invalid native_refused native_io_error ' +
    'native_config_unavailable native_binding_unconfirmed observation_stopped inbox_busy ' +
    'inbox_unavailable experimental_inbox_full pending_or_uncertain duplicate_response_id ' +
    'duplicate invalid_event session_missing document_missing binding_changed source_unverified witness_recovered ' +
    'source_mismatch:selection_missing source_mismatch:tab_id source_mismatch:frame_id ' +
    'source_mismatch:document_lifecycle source_mismatch:document_id source_mismatch:url_pin ' +
    'source_mismatch_url_pin not_GPT_conversation tab_response_timeout unknown_action ' +
    'block_taller_than_viewport screenshot_failed region_unverified debugger_attach_failed capture_visual_failed ' +
    'visual_marker_duplicate visual_markers_unavailable visual_markers_script_missing visual_scroll_failed ' +
    'visual_markers_lost_after_scroll visual_bounds_too_small visual_capture_empty visual_blank_frame ' +
    'visual_save_failed visual_block_taller_than_viewport unexpected_error'
  ).split(' '));
  const id = value => typeof value === 'string' &&
    /^(?:[a-f0-9]{32}|[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}|fallback-turn-[0-9]{1,8})$/i.test(value)
    ? value.toLowerCase() : '';
  let writing = Promise.resolve(), sending, scheduled = false, retryAt = 0;
  const recent = new Map();
  const storageJob = action => {
    const pending = writing.then(action);
    writing = pending.catch(() => {});
    return pending;
  };
  const load = async () => {
    const rows = (await storage.get(key))[key];
    return Array.isArray(rows) ? rows.filter(row => row.at_ms >= now() - retention) : [];
  };
  const signature = row => JSON.stringify([Math.floor(row.at_ms / 60_000),
    row.stage, row.reason, row.cause, row.response_id, row.document_id, row.binding_id, row.inbox_id]);

  function flush() {
    if (sending) return sending;
    sending = (async () => {
      for (let count = 0; count < 4; count++) {
        const batch = await storageJob(async () => (await load()).slice(0, batchSize));
        if (!batch.length) return true;
        if (!(await transmit(batch))?.ok) throw Error('capture_trace_unavailable');
        const acknowledged = new Set(batch.map(signature));
        await storageJob(async () => storage.set({[key]: (await load())
          .filter(row => !acknowledged.has(signature(row)))}));
      }
      schedule();
      return true;
    })().catch(() => {
      retryAt = now() + 60_000;
      return false;
    }).finally(() => { sending = undefined; });
    return sending;
  }

  function schedule() {
    if (scheduled || now() < retryAt) return;
    scheduled = true;
    setTimeout(() => { scheduled = false; void flush(); }, 750);
  }

  async function record(input) {
    if (!stages.has(input.stage) || !storage?.get || !storage?.set) return;
    const clock = now();
    const at = Number.isSafeInteger(input.at_ms) && Math.abs(clock - input.at_ms) <= 120_000
      ? input.at_ms : clock;
    const row = {at_ms: at, stage: input.stage,
      reason: reasons.has(input.reason) ? input.reason : 'unexpected_error',
      cause: reasons.has(input.cause) ? input.cause : '',
      response_id: id(input.response_id), document_id: id(input.document_id), binding_id: id(input.binding_id),
      inbox_id: Number.isSafeInteger(input.inbox_id) && input.inbox_id > 0 ? input.inbox_id : 0};
    const token = signature(row);
    if (recent.has(token)) return;
    recent.set(token, true);
    if (recent.size > cap) recent.delete(recent.keys().next().value);
    try {
      await storageJob(async () => {
        const rows = await load();
        if (!rows.some(prior => signature(prior) === token))
          await storage.set({[key]: [...rows, row].slice(-cap)});
      });
      schedule();
    } catch (_) {
      recent.delete(token);
    }
  }
  return {record, flush};
}
