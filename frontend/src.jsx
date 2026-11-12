import React, { useEffect, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { isTauri } from '@tauri-apps/api/core';
import { activeTask, guardStates, observations, taskNames, taskStates, useDesktopNetwork } from './desktop.jsx';
import {
  Activity, ArrowRight, Check, ChevronRight, CircleHelp, Clock3, Globe2, GraduationCap,
  House, LayoutDashboard, LockKeyhole, RotateCcw, ScanLine, ShieldCheck, Wifi,
  Gauge, MessageCircle, Settings, Share2, PanelTop,
} from 'lucide-react';
import './style.css';
import { QuickDesk } from './quick.jsx';
import { ThemeToggle } from './preferences.jsx';
import { network } from './desktop.jsx';
import { AgentChat, FeatureSections, TaskEvidence } from './workspace.jsx';
import { SettingsPanel, ProfilesPanel, HistoryPanel, CampusSessions } from './settings.jsx';
import { ProxyPanel, ProxySummary } from './proxy.jsx';
import { DiagnosisOptions, SpeedOptions, RepairPanel } from './diagnosis.jsx';

const terminal = new Set(['issue', 'clear', 'cancelled']);
const stages = ['设备连接', '本地网关', 'DNS 解析', '互联网访问'];
const navigation = [
  ['overview', '网络概览', LayoutDashboard],
  ['diagnosis', '检查与修复', ScanLine],
  ['speed', '测速与质量', Gauge],
  ['proxy', '代理与共享', Share2],
  ['history', '历史与报告', Clock3],
  ['agent', '网络助手', MessageCircle],
  ['settings', '设置', Settings],
];

function SignalArt() {
  return <div className="signal" aria-hidden="true">
    <svg viewBox="0 0 360 240" fill="none">
      <defs>
        <radialGradient id="glow"><stop stopColor="#39d4be" stopOpacity=".34"/><stop offset="1" stopColor="#39d4be" stopOpacity="0"/></radialGradient>
        <linearGradient id="orbit"><stop stopColor="#74e4d1" stopOpacity=".12"/><stop offset=".57" stopColor="#74e4d1" stopOpacity=".65"/><stop offset="1" stopColor="#74e4d1" stopOpacity=".1"/></linearGradient>
      </defs>
      <circle cx="180" cy="120" r="110" fill="url(#glow)"/>
      <path d="M0 120h360M180 0v240M40 70h280M40 170h280M80 0v240M280 0v240" stroke="#b3efe9" opacity=".12"/>
      <circle cx="180" cy="120" r="108" stroke="url(#orbit)" strokeDasharray="2 5"/>
      <circle cx="180" cy="120" r="82" stroke="url(#orbit)"/>
      <circle cx="180" cy="120" r="56" stroke="url(#orbit)"/>
      <circle cx="180" cy="120" r="39" fill="#185c63" stroke="#63e1ca" strokeOpacity=".65"/>
      <path d="M159 113a34 34 0 0 1 42 0m-35 8a23 23 0 0 1 28 0m-21 8a12 12 0 0 1 14 0" stroke="#8ffce4" strokeWidth="3" strokeLinecap="round"/>
      <circle cx="180" cy="136" r="2.5" fill="#8ffce4"/>
      <circle cx="236" cy="60" r="4" fill="#8ffce4"/><circle cx="104" cy="149" r="3" fill="#55bea9"/><circle cx="271" cy="178" r="3" fill="#55bea9"/>
    </svg>
  </div>;
}

function App({ desktop }) {
  const live = useDesktopNetwork(desktop);
  const [previewScene, setScene] = useState(() => {
    const saved = localStorage.getItem('network-preview-scene');
    return saved === 'home' || saved === 'campus' ? saved : null;
  });
  const quick=new URLSearchParams(window.location.search).get('quick')==='1';
  const [page, setPage] = useState(quick?'agent':'overview');
  useEffect(()=>{const navigate=event=>{if(navigation.some(([id])=>id===event.detail))setPage(event.detail);};window.addEventListener('network-navigate',navigate);return()=>window.removeEventListener('network-navigate',navigate);},[]);
  useEffect(()=>{if(!quick)return;const close=event=>{if(event.key==='Escape')network('hide_quick');};window.addEventListener('keydown',close);return()=>window.removeEventListener('keydown',close);},[quick]);
  const [agentSource, setAgentSource] = useState(null);
  const [task, setTask] = useState(null);
  const [history, setHistory] = useState([]);
  const rawScene = desktop ? live.status?.scene : previewScene;
  const scene = rawScene === 'unselected' ? null : rawScene;
  const campus = scene === 'campus';
  const running = task?.status === 'running';
  const sceneHistory = history.filter(record => record.scene === scene);
  const latestCheck = sceneHistory.find(record => record.status !== 'cancelled');
  const internetStatus = { issue: '待复测', clear: '可访问' }[latestCheck?.status] ?? '待检测';

  useEffect(() => {
    if (!running) return;
    const timer = window.setTimeout(() => {
      if (task.step < 3) {
        setTask({ ...task, step: task.step + 1 });
        return;
      }
      const record = { ...task, status: task.retest || task.scene === 'campus' ? 'clear' : 'issue' };
      setTask(record);
      setHistory(records => [record, ...records]);
    }, 650);
    return () => window.clearTimeout(timer);
  }, [task, running]);

  async function selectScene(value) {
    if (value === scene) return;
    if (desktop) {
      await live.selectScene(value);
    } else {
      setScene(value);
      localStorage.setItem('network-preview-scene', value);
    }
    setTask(null);
    setAgentSource(null);
    setPage('overview');
  }

  function start(retest = false, destination = 'diagnosis') {
    if (desktop) {
      setPage(destination);
      return live.start('diagnose');
    }
    setTask({ id: crypto.randomUUID(), scene, step: 0, retest, status: 'running', time: new Date() });
    setPage(destination);
  }

  function cancel() {
    const record = { ...task, status: 'cancelled' };
    setTask(record);
    setHistory(records => [record, ...records]);
  }

  const liveHistory = live.history.filter(record => record.sceneRevision === live.status?.sceneRevision);
  function latestTask(...kinds) {
    return [live.task, ...liveHistory].find(record => record && kinds.includes(record.kind));
  }

  const diagnosis = latestTask('diagnose');
  const speed = latestTask('speed');
  const campusTask = latestTask('campus_auth', 'campus_guard');
  const campusRetest = [campusTask, ...liveHistory].find(record =>
    record && ['campus_auth', 'campus_guard'].includes(record.kind) && record.evidence.length
  )?.evidence[0];
  const guard = guardStates[live.status?.guard] ?? '待检测';
  const diagnosisRunning = desktop ? activeTask(diagnosis) : running;
  const pages = campus
    ? [...navigation.slice(0, 2), ['campus', '校园连接', GraduationCap], ...navigation.slice(2)]
    : navigation;
  const title = scene ? pages.find(([id]) => id === page)?.[1] : '选择网络场景';
  if (quick && desktop) return <QuickDesk live={live}/>;
  return <div className={`shell ${page === 'agent' ? 'agent-workspace' : ''} ${quick?'quick-shell':''}`}>
    <aside className="sidebar">
      <div className="brand"><img className="brand-mark" src="/network-desk.svg" width="40" height="40" alt="个人网络助手图标"/><div>个人网络助手<small>NETWORK DESK</small></div></div>
      {scene && <>
      <div className="nav-caption">工作区</div>
      <nav aria-label="工作区">
        {pages.map(([id, label, Icon]) => <button key={id} className={page === id ? 'nav active' : 'nav'} aria-current={page === id ? 'page' : undefined} onClick={() => {
          if (id === 'agent') setAgentSource(null);
          setPage(id);
        }}><Icon size={18}/>{label}{page === id && <span className="nav-dot"/>}</button>)}
      </nav>
      </>}
      <div className="sidebar-bottom">
        <div className="scene-label">网络场景</div>
          <div className="switch" role="group" aria-label="网络场景">
            <button aria-pressed={scene === 'home'} disabled={desktop && (!live.status || live.busy)} onClick={() => selectScene('home')}><House size={16}/> 家庭网络</button>
            <button aria-pressed={campus} disabled={desktop && (!live.status || live.busy)} onClick={() => selectScene('campus')}><GraduationCap size={17}/> 校园网络</button>
          </div>
        <div className="sidebar-note"><ShieldCheck size={17}/><div><strong>本地工作区</strong><span>{desktop ? '本机服务' : '模拟数据 · 界面评审'}</span></div><div className="sidebar-icons">{desktop&&<button className="icon-theme" aria-label="打开快捷窗口" title="快捷窗口" onClick={()=>network('show_quick')}><PanelTop size={18}/></button>}<ThemeToggle/></div></div>
      </div>
    </aside>

    <main>
      {quick&&<nav className="quick-nav" aria-label="快捷窗口"><button onClick={()=>setPage('overview')}>网络状态</button><button onClick={()=>setPage('agent')}>助手</button><button onClick={()=>setPage('speed')}>测速</button><button onClick={()=>network('open_main',{page})}>完整窗口 ↗</button><button aria-label="关闭快捷窗口" onClick={()=>network('hide_quick')}>×</button></nav>}
      <header className="topbar">
        <div className="breadcrumb">工作区 <ChevronRight size={14}/> <strong>{title}</strong></div>
        {quick&&<ThemeToggle/>}<span className="preview"><span/> {desktop ? '本机运行' : '界面预览'}</span>
      </header>
      <div className="content">
        {desktop && live.error && <div className="callout" role="alert">
          <div><strong>本机操作失败</strong><p>{live.error}</p></div>
          <button disabled={live.busy} onClick={live.retry}>刷新状态</button>
          <button disabled={live.busy} onClick={live.restart}>重启本机服务</button>
        </div>}
        {!scene ? <section className="panel">
          <h1>{desktop && !live.status ? '正在连接本机服务' : '选择网络场景'}</h1>
          {(!desktop || live.status) && <p>请先在侧栏选择家庭网络或校园网络。之后可随时切换。</p>}
        </section> : <>
        <div className="page-head">
          <div><div className="eyebrow"><span/> {campus ? 'CAMPUS NETWORK' : 'HOME NETWORK'}</div>
          <h1>{title}</h1>
          <p>{page === 'overview' ? (campus ? '查看校园网状态，确认认证与守护是否就绪。' : '看清网络状态，遇到断网时知道下一步。') : page === 'diagnosis' ? '从设备连接到互联网，逐层定位问题。' : page === 'history' ? '回看检查、复测与网络事件。' : {
            campus: '集中查看校园网档案、认证与守护。',
            speed: '检查网络质量，比较不同节点与路径。',
            proxy: '管理本机代理、节点和共享设备。',
            agent: '结合当前场景与检查结果，讨论下一步。',
            settings: '管理应用偏好、档案和数据。',
          }[page]}</p></div>
          {page !== 'agent' && <button className="secondary" onClick={() => {
            setAgentSource(title);
            setPage('agent');
          }}><MessageCircle size={16}/> 问网络助手</button>}
        </div>

        {page === 'overview' && <>
          <section className="hero">
            <SignalArt/>
            <div className="hero-copy">
              <span className="hero-kicker"><span/> 当前工作场景</span>
              <h2>{campus ? '校园网络' : '家庭网络'}</h2>
              <p>{campus ? '先检查网络，再确认校园认证与守护状态。' : '网页打不开或连接不稳定？先做一次快速检查。'}</p>
              <button className="hero-button" disabled={desktop && !diagnosisRunning && (live.blocked || !live.available('diagnose'))} onClick={() => diagnosisRunning ? setPage('diagnosis') : start()}><ScanLine size={18}/>{diagnosisRunning ? '查看检查进度' : '开始网络检查'}<ArrowRight size={16}/></button>
            </div>
          </section>
          <div className="section-head"><h2>连接概况</h2><span>{desktop ? '本机检测' : '模拟数据'}</span></div>
          <div className="cards">
            <Status icon={Wifi} title={desktop ? "本地网关" : "设备连接"} value={desktop ? live.status.gateway.value ?? '待检测' : latestCheck ? '连接正常' : '待检测'} detail="Wi-Fi 或有线连接"/>
            <Status icon={Globe2} title="互联网访问" value={desktop ? observations[live.status.connection] : internetStatus} detail={desktop ? '外网连通探针' : 'DNS 与外网连通性'}/>
            {campus ? <Status icon={ShieldCheck} title="校园守护" value={desktop ? guard : "未启用"} detail="认证后按需开启"/> : <Status icon={Activity} title="最近检查" value={desktop ? taskStates[diagnosis?.state] ?? '暂无记录' : sceneHistory.length ? resultLabel(sceneHistory[0]) : '暂无记录'} detail="当前家庭场景"/>}
          </div>
          {desktop ? <ProxySummary onOpen={() => setPage('proxy')}/> : <div className="callout"><Share2 size={20}/><p>界面预览，代理状态未检测。</p><button onClick={() => setPage('proxy')}>查看代理与共享</button></div>}
          <div className="callout"><CircleHelp size={20}/><div><strong>{campus ? '需要查看校园网认证？' : '第一次排查网络问题？'}</strong><p>{campus ? '校园连接集中展示档案、门户认证和守护状态。' : '从快速检查开始，结果会告诉你可以先尝试哪一步。'}</p></div><button onClick={() => setPage(campus ? 'campus' : 'diagnosis')}>{campus ? '校园连接' : '检查与修复'} <ChevronRight size={16}/></button></div>
        </>}

        {desktop && page === 'diagnosis' && <section className="panel">
          <div className="panel-head"><h2>网络检查</h2>
            {diagnosisRunning
              ? <button className="secondary" disabled={live.busy} onClick={live.cancel}>取消检查</button>
              : <button className="primary" disabled={live.blocked || !live.available('diagnose')} onClick={() => start()}>{diagnosis ? '运行复测' : '开始网络检查'}</button>}
          </div>
          {diagnosis ? <TaskEvidence task={diagnosis}/> : <p>检查默认网关和外网连通性。</p>}
        </section>}
        {!desktop && page === 'diagnosis' && <section className="panel">
          <div className="panel-head"><div><span className="eyebrow">QUICK CHECK</span><h2>{task ? (task.retest ? '网络复测' : '无法上网检查') : '从一次快速检查开始'}</h2></div>
            {running ? <button className="secondary" onClick={cancel}>取消检查</button> : !task && <button className="primary" onClick={() => start()}>开始网络检查 <ArrowRight size={16}/></button>}
          </div>
          {!task && <p className="muted">依次检查设备连接、网关、DNS 和外网访问。当前使用固定演示样本。</p>}
          {task && <>
            <div className="steps" aria-live="polite">{stages.map((name, index) => {
              let label = '等待';
              if (task.status === 'clear') label = '通过';
              if (task.status === 'issue') label = ['通过', '通过', '异常', '证据不足'][index];
              if (running && index <= task.step) label = index < task.step ? '通过' : '检查中';
              if (task.status === 'cancelled') label = index < task.step ? '通过' : '已停止';
              return <div className="step" key={name}><span className="step-number">{label === '通过' ? <Check size={15}/> : String(index + 1).padStart(2, '0')}</span>{name}<span className={`badge ${label === '异常' ? 'warning' : ''}`}>{label}</span></div>;
            })}</div>
            {terminal.has(task.status) && <div className={`result ${task.status === 'issue' ? 'issue' : ''}`} role="status">
              <div><h3>{resultLabel(task)}</h3><p>{task.status === 'issue' ? '样本中网关可达，但域名解析请求超时。可以先重新连接 Wi-Fi，再运行复测。' : task.status === 'clear' ? '正常样本中，DNS 和互联网访问检查均通过。' : '演示检查已停止，可以重新开始。'}</p></div>
              <button className="secondary" onClick={() => start(task.status !== 'cancelled')}><RotateCcw size={16}/>{task.status === 'cancelled' ? '重新检查' : '运行复测'}</button>
            </div>}
          </>}
        </section>}

        {desktop && page === 'history' && <section className="panel">
          <div className="panel-head"><h2>当前场景任务记录</h2><span className="badge">{liveHistory.length} 条</span></div>
          {liveHistory.length ? liveHistory.map(record => <details key={record.taskId}>
            <summary>{taskNames[record.kind]} · {taskStates[record.state]}</summary>
            <TaskEvidence task={record}/>
          </details>) : <p>任务结束后，记录会出现在这里。</p>}
        </section>}
        {!desktop && page === 'history' && <section className="panel">
          <div className="panel-head"><div><span className="eyebrow">CHECK HISTORY</span><h2>{campus ? '校园' : '家庭'}检查记录</h2></div><span className="badge">{sceneHistory.length} 条</span></div>
          {sceneHistory.length ? <div className="steps">{sceneHistory.map(record => <div className="step" key={record.id}><Clock3 size={17}/><div>{record.retest ? '网络复测' : '无法上网检查'}<small>{record.time.toLocaleTimeString('zh-CN')}</small></div><span className={`badge ${record.status === 'issue' ? 'warning' : ''}`}>{resultLabel(record)}</span></div>)}</div> : <p className="muted">完成或取消一次检查后，记录会出现在这里。</p>}
        </section>}

        {desktop && page === 'campus' && <>
          <ProfilesPanel onChange={live.retry} onTask={live.start}/>
          <div className="cards">
            <Status icon={GraduationCap} title="校园档案" value={live.available('campus_auth') ? '可用' : '不可用'} detail="使用本机绑定的活动档案"/>
            <Status icon={LockKeyhole} title="最近校园复测" value={observations[campusRetest?.result] ?? "待检测"} detail="认证后外网连通性"/>
            <Status icon={ShieldCheck} title="校园守护" value={guard} detail="守护启停需要原生确认"/>
          </div>
          <section className="panel campus-actions">
            <div className="panel-head"><h2>认证与守护</h2></div>
            <div className="chat-actions">
              <button className="primary" disabled={live.blocked || !live.available('campus_auth')} onClick={() => live.confirm('campus_auth', true)}>校园认证并复测</button>
              <button className="secondary" disabled={live.blocked || !live.available('campus_guard')} onClick={() => live.confirm('campus_guard', live.status.guard === 'inactive')}>{live.status.guard === 'inactive' ? '启用校园守护' : '停止校园守护'}</button>
            </div>
            {live.notice && <p role="status">{live.notice}</p>}
            {campusTask && <TaskEvidence task={campusTask}/>}
          </section>
        </>}
        {!desktop && page === 'campus' && <div className="cards">
          <Status icon={GraduationCap} title="校园档案" value="未配置" detail="待接入本地档案"/>
          <Status icon={LockKeyhole} title="门户认证" value="待检测" detail="待接入校园门户"/>
          <Status icon={ShieldCheck} title="校园守护" value="未启用" detail="等待认证与网络匹配"/>
        </div>}

        <div className="agent-page" hidden={page !== 'agent'}><AgentChat
          key={desktop ? live.status.sceneRevision : scene}
          live={desktop ? live : null}
          liveTask={desktop ? live.task : null}
          pageContext={pages.find(([,label]) => label === agentSource)?.[0] || 'agent'}
          context={[campus ? '校园网络' : '家庭网络', agentSource].filter(Boolean).join(' · ')}
          latestResult={latestCheck && resultLabel(latestCheck)}
          task={task && {
            ...task,
            text: running ? `正在检查 ${stages[task.step]}（${task.step + 1}/${stages.length}）`
              : task.status === 'issue' ? '网关可达，DNS 请求超时，外网访问证据不足。'
              : task.status === 'clear' ? '设备、网关、DNS 和外网访问均通过模拟检测。'
              : '检测已取消。',
          }}
          onCheck={retest => start(retest, 'agent')}
          onCancel={cancel}
          onSettings={() => setPage('settings')}
          onNavigate={destination => {if(['campus','proxy','settings','speed'].includes(destination))setPage(destination);}}
        /></div>
        {desktop && page === 'settings' && <SettingsPanel onRefresh={live.retry}/>}
        {desktop && page === 'diagnosis' && <DiagnosisOptions key={scene} campus={campus} live={live}/>}
        {desktop && page === 'speed' && <SpeedOptions live={live}/>}
        {desktop && page === 'history' && <HistoryPanel scene={scene}/>}
        {desktop && page === 'campus' && <CampusSessions sceneRevision={live.status?.sceneRevision}/> }
        {desktop && page === 'diagnosis' && <RepairPanel taskBusy={live.blocked} sceneRevision={live.status?.sceneRevision} retest={id => id ? live.retestRepair(id) : live.start('diagnose')}/> }
        {desktop && page === 'proxy' && live.task?.kind === 'sharing_check' && <TaskEvidence task={live.task}><button disabled={live.busy || !activeTask(live.task)} onClick={live.cancel}>取消自检</button></TaskEvidence>}
        {desktop && page === 'proxy' && <ProxyPanel sceneRevision={live.status?.sceneRevision} onCheck={() => live.start('sharing_check')}/> }
        {(page !== 'agent' && (!desktop || !['proxy', 'settings', 'history', 'campus', 'diagnosis', 'speed'].includes(page))) && <FeatureSections page={page} campus={campus} desktop={desktop}/>}
        </>}
        <footer><span><ShieldCheck size={15}/> {desktop ? '本机服务 · 实时检测' : '演示模式 · 使用模拟数据'}</span><span>{desktop ? '个人网络助手' : '桌面界面 · 评审版'}</span></footer>
      </div>
    </main>
  </div>;
}

function Status({ icon: Icon, title, value, detail }) {
  return <article className="status-card"><div className="status-top"><span className="tile-icon"><Icon size={19}/></span><span>{title}</span></div><strong>{value}</strong><p>{detail}</p></article>;
}

function resultLabel(task) {
  return { issue: '发现 DNS 异常', clear: '样本检查通过', cancelled: '检查已取消' }[task.status];
}

createRoot(document.getElementById('root')).render(<App desktop={isTauri()}/>);
