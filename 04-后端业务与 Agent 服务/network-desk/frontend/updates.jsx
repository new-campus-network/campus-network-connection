import React,{useEffect,useState} from 'react';
import {NoticeDialog} from './dialog.jsx';
import {network} from './desktop.jsx';
export function UpdatePanel({version}){
  const [popup,setPopup]=useState('');
  const [value,setValue]=useState({state:'idle',message:'点击检查更新。'});
  const busy=['checking','downloading'].includes(value.state);
  useEffect(()=>{let current=true;const read=()=>network('update_status').then(v=>{if(current)setValue(v);}).catch(()=>{});read();const timer=setInterval(read,1000);return()=>{current=false;clearInterval(timer);};},[]);
  async function check(){setValue(v=>({...v,state:'checking',message:'正在检查更新…'}));try{const result=await network('update_check');setValue(result);if(result.state==='current'||result.state==='failed'||result.state==='unavailable')setPopup(result.message);}catch{setValue({state:'failed',message:'检查失败，请重试。'});}}
  return <div className="update-panel"><NoticeDialog message={popup} onClose={()=>setPopup('')}/><h3>本机更新</h3><p>当前版本 {version||'读取中…'}{value.latest&&` · 最新版本 ${value.latest}`}</p>
    <button disabled={busy} onClick={check}>{value.state==='checking'?'正在检查…':'检查更新'}</button>
    {value.state==='available'&&<button onClick={async()=>{try{setValue(await network('update_download'));}catch{setValue({state:'failed',message:'下载失败，请重试。'});}}}>下载新版本 {value.latest}</button>}
    {value.state==='downloading'&&<progress aria-label="更新下载进度" value={value.received||0} max={value.total||1}/>}
    {value.state==='downloaded'&&<button onClick={async()=>{try{const status=await network('status');await network('confirm',{action:'update_apply',target:'local',params:{},sceneRevision:status.sceneRevision});}catch{setValue(v=>({...v,message:'安装未完成，请重试；原版本保留。'}));}}}>安装更新并重启</button>}
    <p role="status">{value.message}</p></div>;
}
