"""Keep Tk clipboard tests away from the user's real Windows clipboard."""
import tkinter as tk
import pytest

@pytest.fixture(autouse=True)
def private_test_clipboard(monkeypatch):
    state = {'text': ''}
    def clear(self, **kwargs):
        state['text'] = ''
    def append(self, string, **kwargs):
        state['text'] += str(string)
    def get(self, **kwargs):
        return state['text']
    monkeypatch.setattr(tk.Misc, 'clipboard_clear', clear)
    monkeypatch.setattr(tk.Misc, 'clipboard_append', append)
    monkeypatch.setattr(tk.Misc, 'clipboard_get', get)
