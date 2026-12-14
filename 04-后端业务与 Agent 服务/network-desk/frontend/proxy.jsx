import React, { useEffect, useState } from 'react';
import { network, waitOperation } from './desktop.jsx';

export function ProxyPanel({ sceneRevision, onCheck }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [text, setText] = useState('');
  const [url, setUrl] = useState('');
  const [upstream, setUpstream] = useState(false);
  const [notice, setNotice] = useState('');
  const [guides, setGuides] = useState([]);
  async function refresh() { setData(await network('proxy')); }
  useEffect(() => {
    let current = true;
    const read = () => network('proxy').then(value => { if (current) setData(value); }).catch(error => { if (current) setError(String(error)); });
    read();
    const timer = setInterval(read, 5000);
    return () => { current = false; clearInterval(timer); };
  }, [sceneRevision]);
  async function action(action, params = {}) {
    setBusy(true); setError(''); setNotice('');
    try {
      const result = await network('confirm', { action, target: 'local', params: action === 'subscription_import' ? {text:'',url:'',...params} : params, sceneRevision });
      if (result) { if(action === 'subscription_import')await waitOperation(result); setNotice('操作完成。'); if (action === 'subscription_import') { setText(''); setUrl(''); } }
      else setNotice('已取消。');
      await refresh();
    } catch (error) { setError(String(error)); }
    finally { setBusy(false); }
  }
  return <section className="panel"><h2>本机代理与授权共享</h2>
    <p>本机端口、透明代理与局域网共享是独立范围。当前端口模式需要在使用的应用中设置 HTTP/SOCKS 代理。</p>
    {data && <>
      {data.operation && <p role="status">最近操作：{data.operation.action} · {data.operation.state} {data.operation.message}
        {data.operation.state === 'running' && <button disabled={busy} onClick={() => action('operation_cancel')}>取消运行操作</button>}</p>}
      <h3>Mihomo {data.engine.version}</h3>
      <p>{data.engine.installed ? '引擎已校验' : '尚未安装引擎'} · {data.engine.running ? `运行中：127.0.0.1:${data.engine.port}` : '未运行'}</p>
      {!data.engine.installed && <button disabled={busy} onClick={() => action('engine_install')}>下载官方引擎（GPL-3.0）</button>}
      <p>生效范围：{data.engine.scope}</p>
      <button disabled={busy || !data.engine.installed || data.engine.running} onClick={() => action('tun_start')}>启用透明代理（管理员授权）</button>
      <button disabled={busy || !data.engine.installed || data.engine.running} onClick={() => action('engine_start')}>启动本机端口</button>
      <button disabled={busy || !data.engine.running} onClick={() => action('engine_stop')}>停止代理</button>
      <h3>Clash 一键导入</h3><label className="file-import">选择 Clash 配置文件<input type="file" accept=".yaml,.yml,.json,.txt" disabled={busy||data.engine.running} onChange={async e=>{const file=e.target.files?.[0];e.target.value="";if(!file)return;if(file.size>50000){setError("文件需小于50KB");return;}try{await action("subscription_import",{text:await file.text()});}catch{setError("无法读取配置文件");}}}/></label><h3>节点订阅</h3><p>支持 Clash YAML/JSON（SS、VMess、Trojan、VLESS、Hysteria2、HTTP、SOCKS5）、VLESS/Hysteria2 URI 与 Base64 订阅。仅导入节点，不执行原配置的规则、脚本或远程 providers。导入前停止引擎；导入失败保留旧节点。</p>
      <label>HTTPS 订阅地址<input type="password" autoComplete="off" value={url} maxLength={2048} onChange={e => setUrl(e.target.value)}/></label>
      <label>或粘贴节点列表<textarea value={text} maxLength={50000} onChange={e => setText(e.target.value)} autoComplete="off"/></label>
      <button disabled={busy || data.engine.running || (!url && !text)} onClick={() => action('subscription_import', url ? { url } : { text })}>导入 / 更新订阅</button>
      {data.subscription.can_update && <button disabled={busy || data.engine.running} onClick={() => action('subscription_refresh')}>从已保存地址更新订阅</button>}
      {data.engine.recovery_required && <p role="alert">节点复测及回退未完成，请停止并重新启动代理后选择原节点：{data.engine.recovery_required.previous}</p>}
      <p>{data.subscription.nodes.length} 个节点，跳过 {data.subscription.rejected} 条不支持记录。</p>
      {data.engine.groups.map(group => <p key={group.name}><label>{group.name}<select disabled={busy} value={group.current ?? ''} onChange={e => action('node_switch', { group: group.name, node: e.target.value })}>
        {group.nodes.map(node => <option key={node}>{node}</option>)}
      </select></label></p>)}
      <h3>HTTP / PAC 共享</h3><p>同一局域网中将设备的 Wi-Fi HTTP 代理指向下方地址。先发起连接，再在本机批准对应 IP。热点需在系统设置中开启。</p>
      <label><input type="checkbox" checked={upstream} disabled={busy || data.sharing.running} onChange={e => setUpstream(e.target.checked)}/> 共享经本机代理引擎的出口</label>
      <p><button disabled={busy || data.sharing.running} onClick={() => action('sharing_start', { port: 8080, upstream })}>开启共享</button>
        <button disabled={busy || !data.sharing.running} onClick={() => action('sharing_stop')}>停止共享</button>
        <button disabled={busy || !data.sharing.running} onClick={() => action('sharing_rotate')}>更换共享密码并撤销全部设备</button></p>
      {data.sharing.running && <p>HTTP代理用户名：{data.sharing.username} · 密码：<code>{data.sharing.password}</code>（仅向批准的使用者提供；Basic认证在本地网络传输）</p>}
      {data.sharing.running && data.sharing.addresses.map(item => {
        const host = typeof item === 'string' ? item : item.ip;
        return <p key={host}>HTTP {host}:{data.sharing.port} · PAC http://{host}:{data.sharing.port}/proxy.pac</p>;
      })}
      {data.sharing.running && <button disabled={busy} onClick={onCheck}>检查共享鉴权与出口</button>}
      {data.sharing.running && <button onClick={async () => {
        try { const value = await network('sharing_guides'); setGuides(value.guides); }
        catch (error) { setError(String(error)); }
      }}>显示接入二维码（仅含共享地址）</button>}
      {data.sharing.running && guides.map(guide => <div key={guide.url}><img width="180" height="180" alt={`共享接入指南 ${guide.url}`} src={guide.qr}/><p>{guide.url}</p><p>PAC {guide.pac}</p></div>)}
      {data.sharing.pending.map(ip => <p key={ip}>待批准：{ip}<button disabled={busy} onClick={() => action('sharing_approve', { ip })}>允许此设备</button></p>)}
      {data.sharing.allowed.map(ip => <p key={ip}>已授权：{ip}<button disabled={busy} onClick={() => action('sharing_revoke', { ip })}>撤销并断开连接</button></p>)}
    </>}
    {error && <p role="alert">{error}</p>}{notice && <p role="status">{notice}</p>}
  </section>;
}

export function ProxySummary({ onOpen }) {
  const [snapshot, setSnapshot] = useState(null);
  const [error, setError] = useState('');
  useEffect(() => {
    let current = true;
    const read = () => network('proxy').then(value => { if (current) setSnapshot(value); }).catch(error => { if (current) setError(String(error)); });
    read(); const timer = setInterval(read, 10000);
    return () => { current = false; clearInterval(timer); };
  }, []);
  return <div className="callout"><div><strong>代理与共享状态</strong>
    <p>{snapshot ? `${snapshot.engine.running ? snapshot.engine.scope + '运行中' : '本机代理未运行'} · ${snapshot.sharing.running ? '共享已开启' : '共享未开启'}` : error || '正在读取本机状态…'}</p>
  </div><button onClick={onOpen}>查看代理与共享</button></div>;
}
