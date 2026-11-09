import React, { useEffect, useState } from 'react';
import { ThemeToggle } from './preferences.jsx';
import { network, repairActionLabels, taskStates } from './desktop.jsx';

function useResource(operation, refreshKey = '') {
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  useEffect(() => {
    let current = true;
    network(operation).then(value => { if (current) setData(value); })
      .catch(error => { if (current) setError(String(error)); });
    return () => { current = false; };
  }, [operation, refreshKey]);
  return { data, setData, error, setError };
}

export function SettingsPanel({ onRefresh }) {
  const { data, setData, error, setError } = useResource('settings');
  const [key, setKey] = useState('');
  const [checksum, setChecksum] = useState('');
  const [stagedUpdate, setStagedUpdate] = useState(null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState('');
  async function save(values) {
    setBusy(true); setError(''); setNotice('');
    try {
      setData(await network('save_settings', values));
      setKey(''); setNotice('设置已保存。');
    } catch (error) { setError(String(error)); }
    finally { setBusy(false); }
  }
  return <section className="panel">
    <div className="panel-head"><h2>设置与隐私</h2><ThemeToggle/></div>
    <p>个人网络助手 {data?.app_version||'开发候选'} · 本机核心免注册。下载需拥有此私有仓库访问权限。</p>
    <button onClick={async () => { try { await network('open_release'); } catch (error) { setError(String(error)); } }}>查看 GitHub 版本与下载</button>
    <details><summary>从私有 GitHub 下载包安装更新</summary>
      <p>在上方版本页登录 GitHub，下载对应平台 ZIP 和 SHA-256 文件。先核对来源，再填写该文件中的64位哈希值并选择 ZIP。安装失败会恢复旧版。</p>
      <label>ZIP 的 SHA-256<input value={checksum} onChange={event => setChecksum(event.target.value.trim())} maxLength={64}/></label>
      <button disabled={busy || !/^[0-9a-fA-F]{64}$/.test(checksum)} onClick={async () => {
        setBusy(true); setError('');
        try { setStagedUpdate(await network('stage_update', { sha256: checksum })); }
        catch (error) { setError(String(error)); }
        finally { setBusy(false); }
      }}>选择 ZIP 并校验</button>
      {stagedUpdate && <><p>{stagedUpdate.current} → {stagedUpdate.version} · {stagedUpdate.message}</p>
        <button disabled={busy} onClick={async () => {
          setBusy(true);
          try { const status = await network('status'); await network('confirm', { action: 'update_apply', target: 'local', params: {}, sceneRevision: status.sceneRevision }); }
          catch (error) { setError(String(error)); }
          finally { setBusy(false); }
        }}>确认安装并重启</button></>}
    </details>
    {data && <>
      <h3>DeepSeek 模型</h3>
      <p>云端助手接收本轮问题和经本地脱敏的检测证据。校园密码、模型密钥和订阅令牌由本机保护。</p>
      <p>模型密钥{data.model_key_configured ? '已配置' : '尚未配置'}，模型 {data.model}。</p>
      <label>调用模型<select value={data.model} disabled={busy} onChange={event=>save({model:event.target.value})}>
        {(data.supported_models||['deepseek-flash']).map(model=><option key={model} value={model}>{model}</option>)}
      </select></label>
      <p>连接测试核对所选模型是否可用；更换模型会影响响应时间和API费用。</p>
      <label><input type="checkbox" checked={data.cloud_consent} disabled={busy}
        onChange={event => save({ cloud_consent: event.target.checked })}/> 允许向 DeepSeek 发送本轮问题与脱敏证据</label>
      <form onSubmit={event => { event.preventDefault(); save({ model_key: key }); }}>
        <label>模型 API Key<input type="password" value={key} autoComplete="off"
          onChange={event => setKey(event.target.value)} maxLength={512}/></label>
        <button disabled={busy || !key}>安全保存密钥</button>
        <button type="button" disabled={busy || !data.model_key_configured} onClick={() => save({ model_key: '' })}>删除密钥</button>
      </form>
      <button disabled={busy || !data.model_key_configured || !data.cloud_consent} onClick={async () => {
        setBusy(true); setError('');
        try { const result = await network('test_model'); setNotice(result.message); }
        catch (error) { setError(String(error)); }
        finally { setBusy(false); }
      }}>测试模型连接（不上传检测记录）</button>
      <h3>数据备份与恢复</h3>
      <p>备份包含本机档案与受保护配置。凭据依赖原系统用户的钥匙串 / DPAPI，请保存在可信位置。</p>
      {data.recovery_notice && <p role="alert">{data.recovery_notice}</p>}
      {data.backup_warning && <p role="alert">自动备份未更新，请检查磁盘空间和数据目录权限。</p>}
      <button disabled={busy} onClick={async () => {
        setBusy(true);setError('');
        try { const result=await network('export_data_backup');setNotice(result.saved ? '数据备份已保存。' : '已取消保存。'); }
        catch(error) {setError(String(error));}finally {setBusy(false);}
      }}>导出本机数据备份</button>
      <button disabled={busy} onClick={async () => {
        setBusy(true);setError('');
        try { const result=await network('restore_data_backup');if(result?.restored) {await onRefresh?.();setData(await network('settings'));setNotice('备份已恢复。');} }
        catch(error) {setError(String(error));}finally {setBusy(false);}
      }}>选择备份并恢复</button>
      <h3>记录与运行</h3>
      {[
        ['history_enabled', '记录检查历史与网络事件（默认保留 7 天）'],
        ['notifications', '接收网络异常与恢复通知'],
        ['close_to_tray', '关闭窗口后留驻托盘'],
        ['autostart', '登录系统后启动应用'],
      ].map(([name, label]) => <p key={name}><label><input type="checkbox" checked={data[name]} disabled={busy}
        onChange={event => save({ [name]: event.target.checked })}/> {label}</label></p>)}
      <label>历史保留天数<select value={data.retention_days} disabled={busy}
        onChange={event => save({ retention_days: Number(event.target.value) })}>
        {[1, 7, 14, 30, 90].map(days => <option key={days} value={days}>{days} 天</option>)}
      </select></label>
    </>}
    {error && <p role="alert">{error}</p>}
    {notice && <p role="status">{notice}</p>}
  </section>;
}

const emptyProfile = { name: '', school: '', campus: '', ssid: '', gateway: '', username: '',
  password: '', auth_url: '', official_url: '', selfservice_url: '', login_type: 'cmcc', allow_http: false };

export function ProfilesPanel({ onChange, onTask }) {
  const [revision, setRevision] = useState(0);
  const { data, error, setError } = useResource('profiles', revision);
  const [form, setForm] = useState(emptyProfile);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState('');
  async function perform(operation, payload) {
    setBusy(true); setError(''); setNotice('');
    try {
      const result = await network(operation, payload);
      setRevision(value => value + 1);
      await onChange?.();
      setNotice('操作已完成。');
      return result;
    } catch (error) { setError(String(error)); }
    finally { setBusy(false); }
  }
  async function save(event) {
    event.preventDefault();
    const payload = { ...form };
    if (form.id && !form.password) delete payload.password;
    delete payload.has_password;
    if (await perform('save_profile', payload)) setForm(emptyProfile);
  }
  return <section className="panel">
    <h2>校园档案</h2>
    <p>认证地址只保存主机与路径，查询串和会话参数不会保留；未知门户可使用官方页面人工认证。</p>
    {data?.profiles.map(profile => <div className="step" key={profile.id}>
      <strong>{profile.name}{data.activeProfile === profile.id ? ' · 当前' : ''}</strong>
      <button disabled={busy} onClick={() => setForm({ ...emptyProfile, ...profile, password: '' })}>编辑</button>
      <button disabled={busy} onClick={() => perform('select_profile', { id: profile.id })}>使用此档案</button>
      <button disabled={busy} onClick={() => onTask('profile_validation', { id: profile.id })}>
        验证门户并绑定当前网络
      </button>
      {['official_url', 'selfservice_url'].map(field => profile[field] && <button key={field} disabled={busy} onClick={() => perform('open_profile_url', { id: profile.id, field })}>{field === 'official_url' ? '官方认证页' : '官方自服务'}</button>)}
      <span>{profile.validated ? '已验证绑定' : '待验证绑定'}</span>
      <button disabled={busy} onClick={() => { if (window.confirm('删除档案和已保存的凭据？')) perform('delete_profile', { id: profile.id }); }}>删除</button>
    </div>)}
    <form onSubmit={save}>
      {[
        ['name', '档案名称'], ['school', '学校'], ['campus', '校区'], ['auth_url', '认证门户地址'],
        ['username', '校园账号'], ['password', form.id ? '新密码（留空保留）' : '校园密码'],
        ['ssid', '绑定 Wi-Fi 名称'], ['gateway', '绑定网关'],
        ['official_url', '官方认证页面'], ['selfservice_url', '官方自服务页面'],
      ].map(([name, label]) => <p key={name}><label>{label}<input value={form[name] ?? ''}
        type={name === 'password' ? 'password' : 'text'} required={['name', 'auth_url', 'username'].includes(name)}
        maxLength={name === 'password' ? 256 : 512} autoComplete="off"
        onChange={event => setForm(previous => ({ ...previous, [name]: event.target.value }))}/></label></p>)}
      <label>运营商<select value={form.login_type} onChange={event => setForm(previous => ({ ...previous, login_type: event.target.value }))}>
        <option value="cmcc">移动</option><option value="unicom">联通</option><option value="teacher">教师</option>
      </select></label>
      <p><label><input type="checkbox" checked={form.allow_http} onChange={event => setForm(previous => ({ ...previous, allow_http: event.target.checked }))}/>
        允许此旧门户通过 HTTP 传输凭据（网络可见）</label></p>
      <button disabled={busy}>{form.id ? '保存修改' : '新增档案'}</button>
      <button type="button" onClick={() => setForm(emptyProfile)}>新建</button>
    </form>
    <button disabled={busy} onClick={async () => {
      const result = await perform('export_profiles_file');
      if (result) setNotice(result.saved ? '档案文件已保存。' : '已取消保存。');
    }}>导出无密码档案</button>
    <p><label>导入无密码档案<input type="file" accept="application/json,.json" disabled={busy}
      onChange={async event => {
        const file = event.target.files?.[0];
        if (!file) return;
        if (file.size > 65536) { setError('文件超过 64KB 限制。'); return; }
        try { await perform('import_profiles', JSON.parse(await file.text())); }
        catch { setError('档案文件格式无效。'); }
        event.target.value = '';
      }}/></label></p>
    <button disabled={busy} onClick={() => onTask('portal_discovery', {})}>发现校园认证门户</button>
    <button disabled={busy} onClick={async () => {
      const result = await perform('portal_candidates');
      if (result) setNotice(result.candidates.map(item => item.url).join(' · ') || '暂无候选，请先运行门户发现。');
    }}>查看发现结果</button>
    {error && <p role="alert">{error}</p>}{notice && <p role="status">{notice}</p>}
  </section>;
}

export function HistoryPanel({ scene }) {
  const [revision, setRevision] = useState(0);
  const { data, error, setError } = useResource('history', `${scene}-${revision}`);
  return <section className="panel">
    <h2>已保存的场景记录</h2>
    <p>在设置中启用历史后，记录会在重启后保留。</p>
    {data?.weekly && <div><h3>最近7天汇总</h3>
      <p>{data.weekly.taskCount} 次检查 · {data.weekly.lossEvents} 次外网失败事件 · {data.weekly.recoveryEvents} 次恢复 · {data.weekly.monitoringGaps} 段监测空档</p>
      <p>完整观测的断网时长：{data.weekly.measuredOutageSeconds} 秒；{data.weekly.unmeasuredIntervals} 段无法计时。</p><p>{data.weekly.notice}</p></div>}
    {data?.repairJourneys?.map(journey=><div key={journey.id}><h3>处理与复测</h3>
      <p>{repairActionLabels[journey.action]||journey.action} · {taskStates[journey.actionState]||journey.actionState} · {journey.assessmentLabel}</p>
      <p>处理前任务：{journey.beforeTaskId||'无原始证据'}；复测任务：{journey.afterTaskId||'尚未复测'}</p>
    </div>)}
    {data?.comparisons?.map((comparison, index) => <div key={index}><h3>相同条件前后对照</h3>
      <p>{Object.values(comparison.conditions).join(' · ')}</p>
      <table><thead><tr><th>指标</th><th>上次</th><th>本次</th><th>变化</th></tr></thead><tbody>
        {comparison.changes.map(item => <tr key={item.label}><td>{item.label}</td><td>{item.before} {item.unit}</td><td>{item.after} {item.unit}</td><td>{item.delta > 0 ? '+' : ''}{item.delta} {item.unit}</td></tr>)}
      </tbody></table></div>)}
    <button onClick={() => setRevision(value => value + 1)}>刷新记录</button>
    <button onClick={async () => {
      try { await network('export_report_file'); }
      catch (error) { setError(String(error)); }
    }}>导出下方预览报告</button>
    <button onClick={async () => {
      if (!window.confirm('清除全部场景历史？')) return;
      try { await network('clear_history'); setRevision(value => value + 1); }
      catch (error) { setError(String(error)); }
    }}>清除历史</button>
    {data?.tasks.map(task => <details key={task.taskId}>
      <summary>{task.createdAt} · {task.kind} · {task.state}</summary>
      <pre>{JSON.stringify(task, null, 2)}</pre>
    </details>)}
    {data?.events.map((event, index) => <p key={`${event.createdAt}-${index}`}>{event.createdAt} · {event.category}</p>)}
    {error && <p role="alert">{error}</p>}
  </section>;
}

export function CampusSessions({ sceneRevision }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  async function refresh() {
    setBusy(true); setError('');
    try { setData(await network('campus_sessions')); }
    catch (error) { setError(`${error}。此门户暂不能确认本人会话，请使用已保存的官方自服务地址。`); }
    finally { setBusy(false); }
  }
  return <section className="panel"><h2>本人账号与出口会话</h2>
    <p>与局域网共享设备列表分开。仅已适配的 HTTP Dr.COM 门户支持此查询；HTTPS 门户保持原协议，使用官方入口。</p>
    <button disabled={busy} onClick={refresh}>查询本人会话</button>
    {data && <><p>{data.notice}</p><pre>{JSON.stringify(data, null, 2)}</pre>
      <button disabled={busy || !data.current} onClick={async () => {
        setBusy(true); setError('');
        try {
          const result = await network('confirm', { action: 'campus_logout', target: 'local', params: {}, sceneRevision });
          if (result) await refresh();
        } catch (error) { setError(String(error)); }
        finally { setBusy(false); }
      }}>停止守护并下线本人出口</button></>}
    {error && <p role="alert">{error}</p>}
  </section>;
}
