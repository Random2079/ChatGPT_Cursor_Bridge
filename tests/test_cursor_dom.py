"""Execute the actual Cursor snapshot JS against a small recorded-shape DOM fixture."""
import json
import shutil
import subprocess

import pytest

from bridge.adapters.cdp_cursor import _READ_JS


@pytest.mark.parametrize('stop_visible', [False, True])
def test_transcript_reply_excludes_model_picker_and_hidden_stop(stop_visible):
    node = shutil.which('node')
    if not node:
        pytest.skip('Node required to execute DOM snapshot JS')
    fixture = r'''
const make = (text, cls, visible=true, aria='') => ({
  innerText:text, className:cls, offsetWidth:visible?100:0, offsetHeight:visible?20:0,
  getBoundingClientRect:()=>({width:visible?100:0,height:visible?20:0}),
  getAttribute:()=>aria, contains:()=>false, closest:()=>null, visible
});
const reply=make('BRIDGE_READY','agent-transcript-row-markdown');
const model=make('Grok 4.7 High','markdown-root vscode-model-picker__trigger-markdown');
const stop=make('','',STOP_VISIBLE,'Stop generation');
global.getComputedStyle=e=>({visibility:e.visible?'visible':'hidden',display:e.visible?'block':'none',opacity:'1'});
global.document={title:'Cursor',querySelector:()=>null,querySelectorAll:s=>{
  if(s==='button') return [stop];
  if(s==='.agent-transcript-row-markdown') return [reply];
  if(s.includes('class*=')) return [reply,model];
  return [];
}};
'''.replace('STOP_VISIBLE', json.dumps(stop_visible))
    result = subprocess.run([node, '-e', fixture + '\nconsole.log(JSON.stringify(' + _READ_JS + '));'],
                            text=True, capture_output=True, check=True, timeout=10)
    snap = json.loads(result.stdout)
    assert snap['last'] == 'BRIDGE_READY'
    assert snap['streaming'] is stop_visible
    assert snap['visibleStopCount'] == int(stop_visible)
