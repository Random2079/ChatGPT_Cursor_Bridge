"""Persistent Node DOM evaluator standing in for SyncCdp; no sockets/browser."""
from __future__ import annotations
import json
import shutil
import subprocess
from pathlib import Path

class NodeCdp:
    def __init__(self, options=None):
        self.proc = subprocess.Popen([shutil.which("node"), str(Path(__file__).with_name("chatgpt_dom_runtime.js"))],
            stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,encoding="utf-8")
        self.phases=[]
        self.timeouts=[]
        self.after_phase=None
        self.request(cmd="init",options=options or {})
    def request(self, **request):
        self.proc.stdin.write(json.dumps(request)+"\n");self.proc.stdin.flush()
        line=self.proc.stdout.readline()
        if not line: raise RuntimeError(self.proc.stderr.read())
        out=json.loads(line)
        if "error" in out: raise RuntimeError(out["error"])
        return out.get("result")
    def evaluate(self, expression, await_promise=True, timeout=30):
        import re
        phase=(re.search(r"BRIDGE_CG_PHASE=(\w+)",expression))
        name=phase.group(1) if phase else "read"
        self.phases.append(name);self.timeouts.append(timeout)
        if phase: assert await_promise is False
        result=self.request(cmd="eval",js=expression)
        if self.after_phase: self.after_phase(name,result)
        return result
    def stats(self): return self.request(cmd="stats")
    def call(self, method, params=None, **kwargs):
        assert method == 'Emulation.setFocusEmulationEnabled'
        return {}
    def close(self):
        if self.proc.poll() is None:
            self.request(cmd="quit");self.proc.wait(timeout=3)
            self.proc.stdin.close();self.proc.stdout.close();self.proc.stderr.close()
