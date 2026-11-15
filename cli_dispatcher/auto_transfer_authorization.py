"""Exact one-pair CDP / ACP grants. Never a project or CLI permission."""
import time


class AutoTransferAuthorization:
    def __init__(self, engine, selected):
        self.engine = engine
        self.selected = dict(selected)
        self.operation_id = engine.grant['operation_id']
        self.payload = engine.grant['payload']
        self.revoked = False
        self.leg = 'cursor'
        self.return_payload = None
        self.consumed = set()

    def require_active(self):
        if self.revoked:
            raise RuntimeError('Разрешение автопередачи отозвано')
        grant = self.engine._require()
        if grant['operation_id'] != self.operation_id or time.monotonic() >= grant['deadline']:
            raise RuntimeError('Неверная или истёкшая операция')
        if (grant['gpt_pin'], grant['cursor_pin']) != (self.selected['gpt_pin'], self.selected['cursor_pin']):
            raise RuntimeError('Изменился выбранный чат')
        if (self.engine.gpt.target.target_id, self.engine.cursor.target.target_id) != (
                self.selected['gpt_target'], self.selected['cursor_target']):
            raise RuntimeError('Изменился CDP target')

    def require_payload(self, payload):
        self.require_active()
        expected = self.payload if self.leg == 'cursor' else self.return_payload
        if not isinstance(expected, str) or payload != expected or self.leg in self.consumed:
            raise RuntimeError('Не разрешён этот текст/повтор автопередачи')

    def consume(self, payload, adapter_file):
        self.require_payload(payload)
        expected = 'cdp_cursor.py' if self.leg == 'cursor' else 'cdp_chatgpt.py'
        if adapter_file != expected:
            raise RuntimeError('Разрешение относится к другому CDP-адаптеру')
        self.consumed.add(self.leg)

    def revoke(self):
        self.revoked = True
        from bridge.host_send_gate import forget_live_grant
        forget_live_grant(self)


class AcpPairAuthorization:
    """One bounded GPT→ACP→GPT grant. Not a native Cursor chat and not a CDP pair grant."""

    def __init__(self, engine, selected):
        self.engine = engine
        self.selected = dict(selected)
        self.operation_id = engine.grant['operation_id']
        self.payload = engine.grant['payload']
        self.revoked = False
        self.leg = 'cursor'
        self.return_payload = None
        self.consumed = set()

    def require_active(self):
        if self.revoked:
            raise RuntimeError('Разрешение ACP-пары отозвано')
        grant = self.engine._require()
        if grant['operation_id'] != self.operation_id or time.monotonic() >= grant['deadline']:
            raise RuntimeError('Неверная или истёкшая операция')
        if (grant['gpt_pin'], grant['cursor_pin']) != (self.selected['gpt_pin'], self.selected['cursor_pin']):
            raise RuntimeError('Изменился выбранный чат/назначение')
        if self.engine.gpt.target.target_id != self.selected['gpt_target']:
            raise RuntimeError('Изменился GPT CDP target')
        if self.selected.get('cursor_target') != 'acp-hidden':
            raise RuntimeError('ACP destination повреждён')

    def require_payload(self, payload):
        self.require_active()
        expected = self.payload if self.leg == 'cursor' else self.return_payload
        if not isinstance(expected, str) or payload != expected or self.leg in self.consumed:
            raise RuntimeError('Не разрешён этот текст/повтор ACP-пары')

    def consume(self, payload, adapter_file):
        self.require_payload(payload)
        expected = 'acp_pair.py' if self.leg == 'cursor' else 'cdp_chatgpt.py'
        if adapter_file != expected:
            raise RuntimeError('Разрешение относится к другому адаптеру ACP-пары')
        self.consumed.add(self.leg)

    def revoke(self):
        self.revoked = True
        from bridge.host_send_gate import forget_live_grant
        forget_live_grant(self)
