import React, { useEffect, useState } from 'react';
import { network } from './desktop.jsx';

export function DiagnosisOptions({ campus, live }) {
  const [symptom, setSymptom] = useState('no_internet');
  const [website, setWebsite] = useState('');
  return <section className="panel">
    <h2>按症状检查</h2>
    <form onSubmit={event => {
      event.preventDefault();
      live.start('diagnose', { symptom, ...(website ? { website } : {}) });
    }}>
      <label>遇到的问题<select value={symptom} onChange={event => setSymptom(event.target.value)}>
        <option value="no_internet">无法上网</option><option value="slow">网速慢或卡顿</option>
        <option value="dropouts">频繁掉线</option><option value="website">部分网站异常</option>
        {campus && <option value="auth_failure">校园认证失败</option>}
      </select></label>
      <p><label>需要对照的公开网站（可选）<input type="url" value={website}
        placeholder="https://example.com" maxLength={2048} onChange={event => setWebsite(event.target.value)}/></label></p>
      <p>检查本机接入信息、默认网关、系统 DNS 和外网响应。指定网站独立验证，结果按目标区分。</p>
      <button disabled={live.blocked}>运行所选检查</button>
    </form>
  </section>;
}

export function SpeedOptions({ live }) {
  const [server, setServer] = useState('https://speed.cloudflare.com');
  const [path, setPath] = useState('current');
  const [budget, setBudget] = useState(2000000);
  const [location, setLocation] = useState('');
  const [consent, setConsent] = useState(false);
  return <section className="panel">
    <h2>测速条件与对照</h2>
    <form onSubmit={event => {
      event.preventDefault();
      if (consent) live.start('speed', { server, path, budget_bytes: budget, location });
    }}>
      <label>测速节点<input type="url" required value={server} onChange={event => setServer(event.target.value)} maxLength={2048}/></label>
      <p>默认使用 Cloudflare 自动路由节点。也可填写你获准使用的兼容 /__down 和 /__up 协议的公开节点。</p>
      <label>测试路径<select value={path} onChange={event => setPath(event.target.value)}>
        <option value="current">当前系统路径</option><option value="physical">物理网卡直连（macOS）</option><option value="proxy">本机代理端口（需要先启动代理）</option>
      </select></label>
      <label>流量预算<select value={budget} onChange={event => setBudget(Number(event.target.value))}>
        {[2000000, 15000000, 60000000, 190000000].map(bytes => <option key={bytes} value={bytes}>{bytes / 1000000} MB</option>)}
      </select></label>
      <p><label>对照标签<input value={location} maxLength={80} placeholder="例如客厅、卧室、有线连接"
        onChange={event => setLocation(event.target.value)}/></label></p>
      <p><label><input type="checkbox" checked={consent} onChange={event => setConsent(event.target.checked)}/>
        同意本次测速流量，最长运行 60 秒，可随时取消</label></p>
      <button disabled={live.blocked || !consent}>按以上条件测速</button>
    </form>
    <p>丢包使用固定目标 1.1.1.1 的 10 个 ICMP 样本；ICMP 走系统路由，不通过 HTTP 代理；网络不允许 ICMP 时请结合其他证据判断。负载延迟采用 TCP/TLS 计时。</p>
  </section>;
}

export function RepairPanel({ sceneRevision, retest }) {
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  const [operation, setOperation] = useState(null);
  useEffect(() => {
    if (!operation || operation.state !== 'running') return;
    let current = true;
    const timer = setInterval(async () => {
      try { const value = await network('proxy'); if (current) setOperation(value.operation); }
      catch (error) { if (current) setMessage(String(error)); }
    }, 1000);
    return () => { current = false; clearInterval(timer); };
  }, [operation]);
  async function perform(action) {
    setBusy(true); setMessage('');
    try {
      const result = await network('confirm', { action, target: 'local', params: {}, sceneRevision });
      if (result) {
        const value = await network('proxy'); setOperation(value.operation);
        setMessage('已提交系统操作。管理员确认后会显示结果，请随后复测。');
      } else setMessage('已取消，未修改网络。');
    } catch (error) { setMessage(String(error)); }
    finally { setBusy(false); }
  }
  const blocked = busy || operation?.state === 'running';
  return <section className="panel"><h2>本机处理与恢复</h2>
    <p>修改可能短暂中断联网。操作前保存本机原设置，系统管理员窗口由操作系统提供。网络变更后旧预览失效；恢复需回到同一网络。</p>
    {[
      ['dns_auto', '恢复自动 DNS'], ['dns_public', '使用公共 DNS（1.1.1.1 / 223.5.5.5）'],
      ['disable_system_proxy', '停用系统 HTTP / PAC 代理'], ['reconnect_network', '重新连接当前网络'],
      ['restore_network', '恢复首次处理前设置'],
    ].map(([action, title]) => <button key={action} disabled={blocked} onClick={() => perform(action)}>{title}</button>)}
    {operation && <p role="status">{operation.action} · {operation.state} {operation.message}</p>}
    <button disabled={blocked} onClick={retest}>复测当前网络</button>
    {message && <p role="status">{message}</p>}
  </section>;
}
