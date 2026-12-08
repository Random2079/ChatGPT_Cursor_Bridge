(function installReturnModelReader(){
  if(globalThis.bridgeReturnModelReaderInstalled) return;
  globalThis.bridgeReturnModelReaderInstalled=true;

  document.addEventListener('bridge-return-read-model',event=>{
    const editor=event.target;
    if(!editor?.matches?.('.ProseMirror[contenteditable="true"]') || !editor.isConnected) return;
    const view=editor.pmViewDesc;
    const doc=view?.node;
    if(view?.dom!==editor || doc?.type?.name!=='doc') return;

    // Read the document model, including real hard breaks. Unknown node types
    // cannot be silently omitted from the integrity check.
    const lines=[];
    let supported=true;
    doc.forEach(block=>{
      if(!block.isTextblock){supported=false;return;}
      let line='';
      block.forEach(node=>{
        if(node.isText && typeof node.text==='string') line+=node.text;
        else if(['hard_break','hardBreak'].includes(node.type.name)) line+='\n';
        else supported=false;
      });
      lines.push(line);
    });
    if(supported) editor.dispatchEvent(new CustomEvent('bridge-return-model-text',{detail:lines.join('\n')}));
  },true);
})();
