import React, {useState} from 'react';
import {X, Power, PanelTop} from 'lucide-react';
import {network, activeTask} from './desktop.jsx';
import {ThemeToggle} from './preferences.jsx';
import {AgentChat} from './workspace.jsx';

export function QuickDesk({live}) {
  const [consent,setConsent]=useState(false);
  const scene=live.status?.scene;
  const task=[live.task,...live.history].find(item=>item?.kind==='speed'&&item.sceneRevision===live.status?.sceneRevision);
  const metric=prefix=>task?.evidence?.find(item=>item.targetLabel.startsWith(prefix));
  const open=page=>network('open_main',page?{page}:{});
  return <main className="quick-desk">
    <header className="quick-toolbar"><strong>个人网络助手</strong><button className="icon-theme" aria-label="打开主窗口" title="打开主窗口" onClick={()=>open()}><PanelTop size={18}/></button><ThemeToggle/><button title="隐藏快捷窗口" aria-label="隐藏快捷窗口" onClick={()=>network('hide_quick')}><X size={16}/></button><button title="退出并停止后台服务" aria-label="退出并停止后台服务" onClick={()=>network('quit_app')}><Power size={16}/></button></header>
    <section className="quick-status"><div><strong>{scene==='campus'?'校园网络':scene==='home'?'家庭网络':'尚未选择场景'}</strong><span>{live.status ? ({normal:'互联网可访问',abnormal:'互联网不可达',unknown:'网络状态待检查'}[live.status.connection] || live.status.connection) : '连接本机服务中…'}</span></div><button disabled={live.blocked||!live.available('diagnose')} onClick={()=>live.start('diagnose')}>检查网络</button></section>
    {live.error&&<p role="alert" className="quick-error">{live.error}<button onClick={live.retry}>刷新</button></p>}
    <section className="quick-speed" aria-label="快捷测速">
      <div className="quick-metrics">{[['下载','Mbps'],['上传','Mbps'],['延迟','ms'],['抖动','ms']].map(([name,unit])=>{const item=metric(name);return <div key={name}><span>{name}</span><strong>{item?.measurement==null?'—':item.measurement.toFixed(2)} <small>{unit}</small></strong></div>;})}</div>
      <div className="quick-speed-actions"><label><input type="checkbox" checked={consent} onChange={event=>setConsent(event.target.checked)}/>允许本次 2 MB 测速</label>{activeTask(live.task)?<button disabled={live.busy} onClick={live.cancel}>取消测试</button>:<button disabled={!consent||live.blocked||!live.available('speed')} onClick={()=>live.start('speed',{network:'internet',server:'https://speed.cloudflare.com',path:'current',budget_bytes:2000000,location:''})}>开始测速</button>}</div>
    </section>
    <AgentChat key={live.status?.sceneRevision} compact live={live} liveTask={live.task} context={scene==='campus'?'校园网络':'家庭网络'} pageContext="agent" onNavigate={open}/>
  </main>;
}
