"""React-facing artificial transcript driver; never constructs a model provider."""
from pathlib import Path
import threading
import uuid

from cli_dispatcher.auto_transfer import Message, OfflineAutoTransfer, OfflineMailbox


class AutoTransferDemo:
    def __init__(self, directory: Path):
        self.gpt = OfflineMailbox('offline:gpt')
        self.cursor = OfflineMailbox('offline:cursor')
        self.engine = OfflineAutoTransfer(directory, self.gpt, self.cursor)
        self.cancel = threading.Event()
        self.worker = None

    def prepare(self, text, gpt_pin, cursor_pin):
        if (gpt_pin, cursor_pin) != (self.gpt.pin, self.cursor.pin):
            raise ValueError('Сейчас разрешены только искусственные чаты')
        return self.engine.prepare(text)

    def start(self, operation_id, consent, gpt_pin, cursor_pin):
        if self.worker and self.worker.is_alive():
            raise ValueError('Передача уже выполняется')
        result = self.engine.allow(operation_id, consent, gpt_pin=gpt_pin, cursor_pin=cursor_pin)
        granted = dict(self.engine.grant)
        self.cancel.clear()

        def work():
            try:
                self.gpt.messages.append(Message(self.gpt.pin, str(uuid.uuid4()), granted['floor']+1,
                                                 'assistant', granted['text'], True))
                # Two completed identical observations; output never becomes another command.
                while not self.cancel.wait(.2):
                    state = self.engine.tick()
                    if state['state'] == 'waiting_cursor' and not self.cursor.messages:
                        self.cursor.messages.append(Message(self.cursor.pin, str(uuid.uuid4()), 1, 'assistant',
                            'Учебный отчёт Cursor: задание получено. Код и файлы не изменялись.', True,
                            state['dispatch']))
                    if state['state'] not in ('watching', 'waiting_cursor'):
                        break
            finally:
                if self.cancel.is_set():
                    self.engine.stop()

        # Previous fake replies are not a new reply to this pair's unique dispatch.
        self.cursor.messages.clear()
        self.worker = threading.Thread(target=work, daemon=True)
        self.worker.start()
        return result

    def stop(self, operation_id=None):
        if operation_id is not None and operation_id != self.engine.snapshot().get('operation_id'):
            raise ValueError('Stop относится к другой операции')
        self.cancel.set()
        return self.engine.stop()

    def close(self):
        self.stop()
        if self.worker:
            self.worker.join(timeout=2)
        self.engine.close()
