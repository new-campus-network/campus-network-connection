import React, { useEffect, useState } from 'react';
import { network, repairActionLabels, taskStates, activeTask } from './desktop.jsx';

export function DiagnosisOptions({ campus, live }) {
  const [symptom, setSymptom] = useState('no_internet');
  const [website, setWebsite] = useState('');
  return <section className="panel">
    <h2>按症状检查</h2>
    <form className="diagnosis-form" onSubmit={event => {
      event.preventDefault();
      live.start('diagnose', { symptom, ...(website ? { website } : {}) });
    }}>
      <label>遇到的问题<select value={symptom} onChange={event => setSymptom(event.target.value)}>
        <option value="no_internet">无法上网</option><option value="slow">网速慢或卡顿</option>
        <option value="dropouts">频繁掉线</option><option value="website">部分网站异常</option>
        {campus && <option value="auth_failure">校园认证失败</option>}
      </select></label>
      <label>需要对照的公开网站（可选）<input type="url" value={website}
        placeholder="https://example.com" maxLength={2048} onChange={event => setWebsite(event.target.value)}/></label>
      <p>检查本机接入信息、默认网关、系统 DNS 和外网响应。指定网站独立验证，结果按目标区分。</p>
      <button disabled={live.blocked}>运行所选检查</button>
    </form>
  </section>;
}

export function SpeedOptions({ live }) {
  const task=[live.task,...live.history].find(item=>item?.kind==='speed' && item.sceneRevision===live.status?.sceneRevision);
  const running=activeTask(task);
  const [now,setNow]=useState(Date.now());
  useEffect(()=>{if(!running)return;const timer=setInterval(()=>setNow(Date.now()),1000);return()=>clearInterval(timer);},[running,task?.taskId]);
  const metric=prefix=>task?.evidence?.find(item=>item.targetLabel.startsWith(prefix))?.measurement;
  const elapsed=task?.createdAt?Math.max(0,Math.floor((now-new Date(task.createdAt).getTime())/1000)):0;
  const [server, setServer] = useState('https://speed.cloudflare.com');
  const [mode, setMode] = useState('internet');
  const [lanServer, setLanServer] = useState('');
  const [code, setCode] = useState('');
  const [path, setPath] = useState('current');
  const [budget, setBudget] = useState(2000000);
  const [location, setLocation] = useState('');
  const [consent, setConsent] = useState(false);
  return <section className="panel speed-studio">
    <div className="panel-head"><div><span className="eyebrow">SPEED & QUALITY</span><h2>了解你的连接速度</h2></div><span className="badge">{mode==='lan'?'设备间内网':'互联网'}</span></div>
    <div className="speed-dashboard">
      <div className="speed-display"><span>{running?'正在测量 · '+elapsed+' 秒':task?taskStates[task.state]:'准备好，开始测速'}</span><strong>{metric('下载')==null&&metric('内网下载')==null?'—':Number(metric('下载')??metric('内网下载')).toFixed(2)}<small>Mbps · 下载</small></strong>
        <p>{running?'正在获取真实结果，不显示估算网速或虚构百分比。':'确认范围与流量预算，点击开始。'}</p>
        {running?<button type="button" disabled={live.busy} onClick={live.cancel}>取消本次测速</button>:<button className="primary" type="submit" form="speed-test-form" disabled={live.blocked||!consent}>开始测速</button>}
      </div>
      <div className="speed-metrics">{[['下载',metric('下载')??metric('内网下载'),'Mbps'],['上传',metric('上传')??metric('内网上传'),'Mbps'],['延迟',metric('延迟'),'ms'],['抖动',metric('抖动'),'ms']].map(([label,value,unit])=><div className="metric-tile" key={label}><span>{label}</span><strong>{value==null?'—':Number(value).toFixed(2)} <small>{unit}</small></strong></div>)}</div>
    </div>
    <div className="speed-progress" aria-live="polite"><label htmlFor="speed-progress">{running?'测速进行中 · 最长60秒':task?taskStates[task.state]:'等待开始'}</label>
      {running?<progress id="speed-progress" aria-label="测速进行中，等待测量返回"/>:<progress id="speed-progress" value={task?.state==='succeeded'?100:0} max="100"/>}
    </div>
    <h3>本次测试条件</h3>
    <form id="speed-test-form" onSubmit={event => {
      event.preventDefault();
      if (consent) {
        live.start('speed', { network:mode, server:mode==='lan'?lanServer:server, path:mode==='lan'?'current':path, budget_bytes: budget, location, ...(mode==='lan'?{pairing_code:code}:{}) });
        setCode('');
      }
    }}>
      <label>测速范围<select value={mode} onChange={event=>{setMode(event.target.value);setConsent(false);}}>
        <option value="internet">互联网速度</option><option value="lan">内网速度（设备之间）</option>
      </select></label>
      {mode==='lan' ? <>
        <label>对端测速地址<input type="url" required value={lanServer} onChange={event=>setLanServer(event.target.value)} placeholder="http://192.168.1.20:端口" maxLength={2048}/></label>
        <label>临时配对码<input required type="password" autoComplete="off" value={code} onChange={event=>setCode(event.target.value)} maxLength={128}/></label>
        <p>另一台电脑先打开本软件的内网测速服务，再填入其地址与配对码。使用当前局域网路径，不经过应用代理；若系统 VPN 接管局域网，请先检查路由。HTTP 配对仅适用于可信局域网。</p>
      </> : <>
      <label>测速节点<input type="url" required value={server} onChange={event => setServer(event.target.value)} maxLength={2048}/></label>
      <p>默认使用 Cloudflare 自动路由节点。也可填写你获准使用的兼容 /__down 和 /__up 协议的公开节点。</p>
      <label>测试路径<select value={path} onChange={event => setPath(event.target.value)}>
        <option value="current">当前系统路径</option><option value="physical">物理网卡直连（macOS）</option><option value="proxy">本机代理端口（需要先启动代理）</option>
      </select></label>
      </>}
      <label>流量预算<select value={budget} onChange={event => setBudget(Number(event.target.value))}>
        {[2000000, 15000000, 60000000, 190000000].map(bytes => <option key={bytes} value={bytes}>{bytes / 1000000} MB</option>)}
      </select></label>
      <p><label>对照标签<input value={location} maxLength={80} placeholder="例如客厅、卧室、有线连接"
        onChange={event => setLocation(event.target.value)}/></label></p>
      <p><label><input type="checkbox" checked={consent} onChange={event => setConsent(event.target.checked)}/>
        同意本次测速流量，最长运行 60 秒，可随时取消</label></p>
      <button className="primary" disabled={live.blocked || !consent}>{running?'正在测速…':'确认条件并开始测速'}</button>
    </form>
    {mode==='lan' ? <p>内网结果包含下载、上传、HTTP往返延迟、抖动和负载延迟。它不代表宽带速度；不测 ICMP 丢包。建议使用 15 MB 或更大预算对照房间与网线差异。路由器开启客户端隔离时，设备可能无法互通。</p> : <p>丢包使用固定目标 1.1.1.1 的 10 个 ICMP 样本；ICMP 走系统路由，不通过 HTTP 代理；网络不允许 ICMP 时请结合其他证据判断。负载延迟采用 TCP/TLS 计时。</p>}
    {task&&<details><summary>完整测量证据与条件</summary>{task.evidence.map(item=><p key={item.evidenceId}>{item.targetLabel}：{item.measurement==null?'未获得有效样本':item.measurement.toFixed(2)+' '+item.unit}</p>)}{task.nextSteps.map(step=><p key={step}>{step}</p>)}</details>}
    <details><summary>让另一台设备测试到这台电脑</summary><LanSpeedServer sceneRevision={live.status?.sceneRevision}/></details>
  </section>;
}

function LanSpeedServer({ sceneRevision }) {
  const [state,setState]=useState(null);
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState('');
  useEffect(()=>{
    let current=true;
    const refresh=()=>network('proxy').then(value=>{if(current)setState(value.lan_speed);}).catch(error=>{if(current)setError(String(error));});
    refresh();const timer=setInterval(refresh,3000);
    return ()=>{current=false;clearInterval(timer);};
  },[sceneRevision]);
  async function change(action) {
    setBusy(true);setError('');
    try { const result=await network('confirm',{action,target:'local',params:{},sceneRevision});
      if(result)setState((await network('proxy')).lan_speed);
    } catch(error){setError(String(error));} finally{setBusy(false);}
  }
  return <section className="lan-server" aria-label="内网测速服务">
    <p>仅开放临时测速端口，不共享文件。30 分钟自动关闭；退出应用立即关闭。系统防火墙可能需要你允许可信局域网入站连接。</p>
    {state?.running ? <><p>测速地址：<code>{state.url}</code></p><p>临时配对码：<code>{state.pairing_code}</code></p>
      <button disabled={busy} onClick={()=>change('lan_server_stop')}>关闭内网测速服务</button></>
      : <button disabled={busy||!sceneRevision} onClick={()=>change('lan_server_start')}>在本机开启内网测速服务</button>}
    {error&&<p role="status">{error}</p>}
  </section>;
}

export function RepairPanel({ sceneRevision, retest, taskBusy }) {
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  const [operation, setOperation] = useState(null);
  const [journeys,setJourneys]=useState([]);
  useEffect(() => {

    let current = true;
    const timer = setInterval(async () => {
      try { const value = await network('proxy'); if (current) {setJourneys(value.repairJourneys||[]);const journey=value.repairJourneys?.find(row=>row.id===value.operation?.repairId);setOperation(value.operation?{...value.operation,...(journey?{assessmentLabel:journey.assessmentLabel}:{})}:null);} }
      catch (error) { if (current) setMessage(String(error)); }
    }, 2000);
    return () => { current = false; clearInterval(timer); };
  }, [sceneRevision]);
  async function perform(action) {
    setBusy(true); setMessage('');
    try {
      const result = await network('confirm', { action, target: 'local', params: {}, sceneRevision });
      if (result) {
        const value = await network('proxy'); setOperation(value.operation);
        setMessage(action==='operation_cancel' ? '已请求取消；系统授权阶段可能已完成部分修改，请随后复测或恢复原设置。' : '已提交系统操作。管理员确认后会显示结果，请随后复测。');
      } else setMessage('已取消，未修改网络。');
    } catch (error) { setMessage(String(error)); }
    finally { setBusy(false); }
  }
  const blocked = busy || taskBusy || operation?.state === 'running';
  return <section className="panel"><h2>本机处理与恢复</h2>
    <p>修改可能短暂中断联网。操作前保存本机原设置，系统管理员窗口由操作系统提供。网络变更后旧预览失效；恢复需回到同一网络。</p>
    {[
      ['dns_auto', '恢复自动 DNS'], ['dns_public', '使用公共 DNS（1.1.1.1 / 223.5.5.5）'],
      ['disable_system_proxy', '停用系统 HTTP / PAC 代理'], ['reconnect_network', '重新连接当前网络'],
      ['restore_network', '恢复首次处理前设置'],
    ].map(([action, title]) => <button key={action} disabled={blocked} onClick={() => perform(action)}>{title}</button>)}
    {operation?.state==='running' && <button disabled={busy} onClick={()=>perform('operation_cancel')}>请求取消本次处理</button>}
    {operation && <p role="status">{repairActionLabels[operation.action]||operation.action} · {taskStates[operation.state]||operation.state} {operation.message} {operation.assessmentLabel}</p>}
    <button disabled={blocked} onClick={()=>retest(operation?.repairId && operation.state!=='running' ? operation.repairId : null)}>复测当前网络并记录结果</button>
    {journeys.filter(row=>row.id!==operation?.repairId).slice(0,3).map(row=><div key={row.id}>
      <p>{repairActionLabels[row.action]||row.action} · {row.assessmentLabel}</p>
      <button disabled={blocked||row.actionState==='running'} onClick={()=>retest(row.id)}>复测这次处理</button>
    </div>)}
    {message && <p role="status">{message}</p>}
  </section>;
}
