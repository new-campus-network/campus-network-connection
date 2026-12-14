// Packaged WebView regression suite. Injected only with the explicit smoke-test environment.
(async()=>{
  const checks=[];const wait=ms=>new Promise(resolve=>setTimeout(resolve,ms));
  const check=(name,value)=>{checks.push({name,passed:Boolean(value)});if(!value)throw new Error(name);};
  const ipc=(operation,payload={})=>window.__TAURI_INTERNALS__.invoke('network',{operation,payload});
  const until=async predicate=>{for(let i=0;i<100;i++){if(predicate())return;await wait(100);}throw new Error('UI timeout');};
  try {
    await until(()=>[...document.querySelectorAll('button')].some(el=>el.textContent==='网络助手'));
    [...document.querySelectorAll('.nav')].find(el=>el.textContent==='网络助手').click();
    await until(()=>document.querySelector('.agent-page textarea'));
    const input=document.querySelector('.agent-page textarea');
    const log=document.querySelector('.agent-page .chat-log');
    const count=()=>log.querySelectorAll('.chat-user').length;
    const fill=text=>{Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype,'value').set.call(input,text);input.dispatchEvent(new Event('input',{bubbles:true}));};
    const key=options=>input.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',bubbles:true,cancelable:true,...options}));
    fill('IME regression');await wait(100);
    key({isComposing:true});key({keyCode:229});key({shiftKey:true});key({repeat:true});await wait(150);
    check('IME/Shift/repeat do not send',count()===0);
    key({});key({});await until(()=>count()===1);await wait(250);
    check('Enter sends once despite duplicate event',count()===1);
    fill('');await wait(80);key({});await wait(100);check('Empty Enter does not send',count()===1);
    fill(Array.from({length:40},(_,i)=>`Scroll regression paragraph ${i}: keep the reading position.`).join('\n'));
    await wait(100);key({});await until(()=>count()===2);await wait(200);
    check('Long conversation scrolls',log.scrollHeight>log.clientHeight);
    log.scrollTop=0;await wait(1900);check('Polling preserves top position',log.scrollTop===0);
    const middle=Math.floor((log.scrollHeight-log.clientHeight)/2);log.scrollTop=middle;checks.push({scrollBefore:log.scrollTop,middle,height:log.clientHeight,total:log.scrollHeight});
    await wait(1900);checks.push({scrollAfter:log.scrollTop,height:log.clientHeight,total:log.scrollHeight});check('Polling preserves middle position',Math.abs(log.scrollTop-middle)<2);
    check('Composer within 32px of window bottom',window.innerHeight-input.getBoundingClientRect().bottom<=32);
    await ipc('qa_windows',{resize:true});await wait(400);
    check('Minimum-size composer stays visible',input.getBoundingClientRect().top>0&&window.innerHeight-input.getBoundingClientRect().bottom<=32);
    check('Old assistant shortcuts removed',![...document.querySelectorAll('.agent-page button')].some(el=>['查询网络状态','运行网络检测','询问并允许检测'].includes(el.textContent)));
    const windows=await ipc('qa_windows');check('Close main hides it and shows quick',windows.mainHidden&&windows.quickVisible);
    check('Quick aligns to real monitor work area',windows.aligned);checks.push({geometry:windows});
    await ipc('open_main');await wait(150);check('Restore preserves chat and page',count()===2&&!document.querySelector('.agent-page').hidden);
    await window.__TAURI_INTERNALS__.invoke('bundle_smoke_result',{passed:true,details:checks});
  }catch(error){checks.push({error:String(error)});await window.__TAURI_INTERNALS__.invoke('bundle_smoke_result',{passed:false,details:checks});}
})();
