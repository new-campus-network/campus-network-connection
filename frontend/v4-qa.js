// Explicit packaged WebView QA: uses an isolated store and the existing credential.
(async()=>{
  const checks=[];const wait=ms=>new Promise(resolve=>setTimeout(resolve,ms));
  const check=(name,value)=>{checks.push({name,passed:Boolean(value)});if(!value)throw new Error(name);};
  const ipc=(operation,payload={})=>window.__TAURI_INTERNALS__.invoke('network',{operation,payload});
  const until=async predicate=>{for(let i=0;i<150;i++){if(predicate())return;await wait(200);}throw new Error('UI timeout');};
  try {
    await until(()=>[...document.querySelectorAll('.nav')].some(el=>el.textContent==='网络助手'));
    [...document.querySelectorAll('.nav')].find(el=>el.textContent==='网络助手').click();
    await until(()=>document.querySelector('.chat-cloud-state')?.textContent.includes('云端对话未启用'));
    const before=await ipc('settings');check('Saved credential does not imply sending consent',before.model_key_configured&&!before.cloud_consent);
    const consent=[...document.querySelectorAll('.chat-cloud-state button')].find(el=>el.textContent==='允许向 DeepSeek 发送问题与脱敏数据');
    check('Explicit consent action available',consent);consent.click();
    await until(()=>document.querySelector('.chat-cloud-state')?.textContent==='云端对话已启用');
    const enabled=await ipc('settings');check('User action persists cloud consent',enabled.cloud_consent&&enabled.model_key_configured);
    const input=document.querySelector('.agent-page textarea');
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype,'value').set.call(input,'你好，请用一句话介绍你的网络助手用途。');input.dispatchEvent(new Event('input',{bubbles:true}));
    await wait(100);input.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',bubbles:true,cancelable:true}));
    await until(()=>[...document.querySelectorAll('.agent-page .chat-log strong')].some(el=>el.textContent==='DeepSeek'));
    check('Conversation actually returns cloud provider response',[...document.querySelectorAll('.agent-page .chat-log strong')].some(el=>el.textContent==='DeepSeek'));
    await ipc('save_settings',{cloud_consent:false});
    await until(()=>document.querySelector('.chat-cloud-state')?.textContent.includes('云端对话未启用'));
    check('External settings update immediately changes chat status',true);
    await window.__TAURI_INTERNALS__.invoke('bundle_smoke_result',{passed:true,details:checks});
  }catch(error){checks.push({error:String(error)});await window.__TAURI_INTERNALS__.invoke('bundle_smoke_result',{passed:false,details:checks});}
})();
