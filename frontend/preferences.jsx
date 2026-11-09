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
  return <button className="theme-toggle" aria-label={theme==='dark'?'切换白天模式':'切换夜晚模式'} aria-pressed={theme==='dark'} onClick={()=>{
    localStorage.setItem('network-theme',theme==='dark'?'light':'dark');window.dispatchEvent(new Event('network-theme-change'));
  }}>{theme==='dark'?'☀ 白天':'☾ 夜晚'}</button>;
}

export function ModelPicker({disabled=false,onSettings}) {
  const revision=useRef(0);
  const [data,setData]=useState(null);const [error,setError]=useState('');const [saving,setSaving]=useState(false);
  useEffect(()=>{let current=true;const read=()=>{const version=revision.current;return network('settings').then(value=>{if(current&&version===revision.current)setData(value);}).catch(()=>{if(current)setError('模型设置暂不可用');});};read();const timer=setInterval(read,5000);return()=>{current=false;clearInterval(timer);};},[]);
  async function choose(model) {
    revision.current+=1;setSaving(true);setError('');
    try{setData(await network('save_settings',{model}));}catch{setError('模型切换失败，请重试');}finally{setSaving(false);}
  }
  return <div className="model-picker"><span>当前模型</span><div className="model-choices" role="group" aria-label="助手使用的模型">
    {data?.supported_models?.map(model=><button type="button" key={model} disabled={disabled||saving} aria-pressed={data.model===model} onClick={()=>choose(model)}>{model}</button>)}
    {!data&&<span>读取设置…</span>}</div>
    <span>{saving?'保存中':data?.cloud_consent&&data?.model_key_configured?'云端已启用':'本地助手 · 云端未启用'}</span>
    {onSettings&&<button type="button" onClick={onSettings}>模型设置</button>}{error&&<span role="status">{error}</span>}
  </div>;
}
