import { Sun, Moon } from 'lucide-react';
import React, { useEffect, useState, useRef } from 'react';
import { network } from './desktop.jsx';
import { isTauri } from '@tauri-apps/api/core';

export function ThemeToggle() {
  const read=()=>localStorage.getItem('network-theme')==='dark'?'dark':'light';
  const [theme,setTheme]=useState(read);
  useEffect(()=>{
    const sync=()=>{const next=read();setTheme(next);document.documentElement.dataset.theme=next;if(isTauri())network('window_theme',{dark:next==='dark'}).catch(()=>{});};
    sync();window.addEventListener('storage',sync);window.addEventListener('network-theme-change',sync);
    return()=>{window.removeEventListener('storage',sync);window.removeEventListener('network-theme-change',sync);};
  },[]);
  return <button className="theme-toggle icon-theme" title={theme==='dark'?'切换白天模式':'切换夜晚模式'} aria-label={theme==='dark'?'切换白天模式':'切换夜晚模式'} aria-pressed={theme==='dark'} onClick={()=>{
    localStorage.setItem('network-theme',theme==='dark'?'light':'dark');window.dispatchEvent(new Event('network-theme-change'));
  }}>{theme==='dark'?<Sun size={18}/>:<Moon size={18}/>}</button>;
}

export function ModelPicker({disabled=false,onStatus}) {
  const revision=useRef(0);const readRevision=useRef(0);
  const [data,setData]=useState(null);const [error,setError]=useState('');const [saving,setSaving]=useState(false);
  useEffect(()=>{let current=true;const read=()=>{const version=revision.current;const request=++readRevision.current;return network('settings').then(value=>{if(current&&version===revision.current&&request===readRevision.current){setData(value);onStatus?.(Boolean(value.cloud_consent&&value.model_key_configured),value);}}).catch(()=>{if(current)setError('模型设置暂不可用');});};read();const timer=setInterval(read,5000);const bus=typeof BroadcastChannel==='undefined'?null:new BroadcastChannel('network-settings');if(bus)bus.onmessage=read;window.addEventListener('network-settings-change',read);window.addEventListener('focus',read);return()=>{current=false;clearInterval(timer);bus?.close();window.removeEventListener('network-settings-change',read);window.removeEventListener('focus',read);};},[]);
  async function choose(model) {
    revision.current+=1;setSaving(true);setError('');
    try{setData(await network('save_settings',{model}));}catch{setError('模型切换失败，请重试');}finally{setSaving(false);}
  }
  return <div className="model-picker"><label className="model-select"><span className="sr-only">当前模型</span><select aria-label="当前模型" disabled={disabled||saving||!data} value={data?.model||''} onChange={e=>choose(e.target.value)}>
    {!data&&<option value="">读取模型…</option>}{data?.supported_models?.map(model=><option key={model} value={model}>{model}</option>)}
    </select></label>{error&&<span role="status">{error}</span>}</div>;
}
