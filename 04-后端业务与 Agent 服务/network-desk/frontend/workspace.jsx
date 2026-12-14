import { sendsOnEnter } from './chat-input.mjs';
import React, { useEffect, useRef, useState } from 'react';
import { ModelPicker } from './preferences.jsx';
import { waitOperation, network } from './desktop.jsx';
import { proxyInput } from './proxy-input.mjs';
import { activeTask, observations, taskNames, taskStates } from './desktop.jsx';

export function TaskEvidence({ task, children }) {
  return <div className="chat-tool" aria-live="polite">
    <strong>{taskNames[task.kind]} · {taskStates[task.state]}</strong>
    {task.evidence.map(item => <p key={item.evidenceId}>
      {item.targetLabel} · {item.measurement == null ? observations[item.result] ?? item.result : `${item.measurement.toFixed(2)} ${item.unit}`}
    </p>)}
    {task.nextSteps.map(step => <p key={step}>{step}</p>)}
    {children}
  </div>;
}

const modules = {
  campus: [
    ['校园档案与网络绑定', '选择档案，发现认证门户，验证并绑定当前网络。'],
    ['认证与守护', '手动连接、自动连接、认证后外网复检、守护启停与重登记录。'],
    ['设备与账号会话', '查看本机和本人会话，打开学校官方认证及自服务入口。'],
  ],
  diagnosis: [
    ['按症状检查', '频繁掉线、慢或卡顿、部分网站异常，以及校园场景的认证失败。'],
    ['连接对照', '比较房间、频段和有线或无线连接，保留测试条件与复测结果。'],
  ],
  speed: [
    ['快速检查', '查看网络延迟、抖动和基本连通性。'],
    ['完整测速', '选择测速节点与直连或代理路径，查看流量提示、下载、上传、负载延迟和丢包。'],
    ['结果与对照', '记录测试条件，比较处理前后的结果。'],
  ],
  proxy: [
    ['代理状态', '显示本机透明代理的可用性、生效范围、出口和启停状态。'],
    ['节点与订阅', '查看节点组，导入或更新订阅，测试候选节点。'],
    ['切换与恢复', '预览影响，确认节点切换，同路径复测，失败时查看恢复入口。'],
    ['隧道共享', '启停共享，显示配置二维码，验证共享链路。'],
    ['设备授权', '查看待授权设备，批准或撤销访问。'],
  ],
  history: [
    ['网络时间线', '查看断网、恢复、监测空档及操作结果。'],
    ['脱敏报告', '预览和导出检测条件、诊断证据、处理步骤与复测结果。'],
  ],
  settings: [
    ['模型接入', '接入模型后，助手可根据对话选择应用提供的检测工具，并在用户确认后发起修复。'],
    ['通知与后台运行', '配置通知、托盘和开机自启。'],
    ['档案与凭据', '导入或导出档案，管理本机受保护的凭据。'],
    ['历史与更新', '管理历史清理、应用更新和版本信息。官网：shangwangtong.nanyuai.top'],
    ['首次使用与支持检查', '查看平台、权限、网络适配及可用能力。'],
  ],

};

export function FeatureSections({ page, campus, desktop }) {
  const connected = { campus: ['认证与守护'], speed: ['快速检查', '完整测速'] };
  const sections = modules[page]?.filter(([title]) => !desktop || !connected[page]?.includes(title));
  return <div className="feature-grid">
    {sections?.map(([title, description]) => <section className="panel feature-section" key={title}>
      <div className="panel-head"><h2>{title}</h2><span className="badge">待接入</span></div>
      <p>{page === 'diagnosis' && !campus && title === '按症状检查'
        ? '频繁掉线、慢或卡顿、部分网站异常。' : description}</p>
    </section>)}
  </div>;
}

export function AgentChat({ context, pageContext, task, latestResult, onCheck, onCancel, onSettings, onNavigate, live, liveTask, compact = false }) {
  const [draft, setDraft] = useState('');
  const [messages, setMessageState] = useState([]);
  const channel=useRef(null);const messagesRef=useRef(messages);messagesRef.current=messages;
  const setMessages=update=>{const next=typeof update==='function'?update(messagesRef.current):update;messagesRef.current=next;setMessageState(next);channel.current?.postMessage({type:'state',messages:next});};
  useEffect(()=>{
    if(!live?.status?.sceneRevision || typeof BroadcastChannel==='undefined')return;
    const bus=new BroadcastChannel('network-chat-'+live.status.sceneRevision);channel.current=bus;
    bus.onmessage=event=>{if(event.data?.type==='request')bus.postMessage({type:'state',messages:messagesRef.current});else if(event.data?.type==='state'&&Array.isArray(event.data.messages))setMessageState(event.data.messages.slice(-50));};
    bus.postMessage({type:'request'});return()=>{channel.current=null;bus.close();};
  },[live?.status?.sceneRevision]);
  const [localPending,setLocalPending]=useState(false);
  const [repairChoice, setRepairChoice] = useState(null);
  const log = useRef(null);
  const running = task?.status === 'running';
  const repairPending = task?.status === 'issue' && repairChoice !== task.id;

  const sending = useRef(false);
  async function submit(question) {
    if (!question || sending.current || localPending || live?.blocked || live?.chatPending) return;
    sending.current = true;
    try { await ask(question); } finally { sending.current = false; }
  }

  async function ask(question, diagnosisRequested = false) {
    if(localPending)return;
    if (live) {
      const configuration=proxyInput(question);
      if(configuration){
        setDraft('');setLocalPending(true);
        try{
          const result=await network('confirm',{action:'subscription_import',target:'local',params:{text:"",url:"",...configuration},sceneRevision:live.status.sceneRevision});
          if(result)await waitOperation(result);
          setMessages(previous=>[...previous,{question:'[代理信息已在本机解析，未发送模型]',reply:result?'代理节点已导入。可到“代理与共享”查看节点并确认启动；本次未自动启用系统代理或TUN。':'已取消代理导入，原配置保持不变。',source:'local'}]);
        }catch{
          setMessages(previous=>[...previous,{question:'[本机代理导入]',reply:'导入未完成。请检查Clash格式、订阅地址，或先停止正在运行的代理再重试。原节点保留。',source:'local'}]);
        }finally{setLocalPending(false);}
        return;
      }
      const reply = await live.ask(question, diagnosisRequested, pageContext);
      if (reply) {
        setMessages(previous => [...previous, { question, reply: reply.text, source: reply.source, proposals: reply.proposals, navigationRequests:reply.navigationRequests,retestRequests:reply.retestRequests, toolTrace:reply.toolTrace }]);
        setDraft('');
      }
      return;
    }
    const reply = latestResult
      ? `最近一次模拟检查：${latestResult}。可以再次调用检测工具，查看各项检查结果。`
      : '我还没有当前场景的检查结果。可以运行检测，查看设备连接、网关、DNS 和外网状态。';
    setMessages(previous => [...previous, { question, reply }]);
    setDraft('');
  }

  const [cloudActive,setCloudActive]=useState(false);
  const [cloudSettings,setCloudSettings]=useState(null);
  const [cloudError,setCloudError]=useState('');
  return <section className={`panel agent-chat ${compact ? "compact-agent" : ""}`} aria-labelledby="agent-title">
    <header className="panel-head">
      <div><span className="eyebrow">NETWORK COPILOT</span><h2 id="agent-title">网络助手</h2><p>{context} · {live ? (cloudActive?'网络服务':'本机服务') : '模拟数据'}</p></div>
      {!live && <button className="secondary" onClick={onSettings}>模型未连接 · 前往设置</button>}
    </header>
    <div ref={log} className="chat-log" role="log" aria-label="助手对话" tabIndex={0}>
      <p className="agent-intro"><strong>今天有什么网络问题？</strong><br/>{compact ? '描述网络问题，或粘贴代理配置。' : '你可以描述故障、运行检查，或粘贴Clash配置、订阅链接，在本机完成导入。'}{!live && '当前对话使用本地规则演示。'}</p>
      {messages.map(({ question, reply, source, proposals, navigationRequests, retestRequests, toolTrace }, index) => <React.Fragment key={index}>
        <p className="chat-user"><strong>你</strong> {question}</p>
        <p><strong>{source === 'deepseek' ? 'DeepSeek' : source ? '本地助手' : '网络助手'}</strong> {reply}</p>
        {live && <p className="muted">以上为助手解释；是否恢复以检测和复测记录为准，系统修改仍需确认。</p>}
        {toolTrace?.length>0 && <details><summary>查看本轮工具步骤</summary>{toolTrace.map((step,i)=><p key={i}>{step.label} · {{completed:'已完成',running:'进行中',rejected:'已拒绝',proposed:'等待确认'}[step.outcome]}</p>)}</details>}
        {navigationRequests?.map((request,i)=><button key={'nav'+i} onClick={()=>onNavigate?.(request.page)}>{request.label}</button>)}
        {retestRequests?.map((request,i)=><button key={'retest'+i} disabled={live.blocked} onClick={()=>live.retestRepair(request.operationId)}>{request.label}</button>)}
        {proposals?.map((proposal, proposalIndex) => <div className="chat-tool" key={proposalIndex}>
          <p>待确认计划：{proposal.impact}</p>
          <pre>{JSON.stringify(proposal.params, null, 2)}</pre>
          <button disabled={live.busy || proposal.handled} onClick={async () => {
            const { impact, handled, ...request } = proposal;
            const result = await live.approve(request);
            if (result) setMessages(items => items.map((item, i) => i !== index ? item : { ...item,
              proposals: item.proposals.map((value, j) => j === proposalIndex ? { ...value, handled: true } : value) }));
          }}>查看原生确认并执行</button>
        </div>)}
      </React.Fragment>)}
      {live?.chatPending && <div className="chat-tool"><p>当前步骤：{live.agentProgress?.phase||'读取当前场景证据；修改仅以待确认计划呈现。'}</p><button onClick={live.cancelChat}>取消本轮助手任务</button></div>}
      {liveTask && <TaskEvidence task={liveTask}>
        {activeTask(liveTask) && <button className="secondary" disabled={live.busy} onClick={live.cancel}>取消检测</button>}
      </TaskEvidence>}
      {!live && task && <div className="chat-tool">
        <strong>工具 · {task.retest ? '网络复测' : '轻量网络检测'}</strong>
        <p>{task.text}</p>
        {running && <button className="secondary" onClick={onCancel}>取消检测</button>}
        {repairPending && <div className="chat-actions">
          <p>建议重新连接当前 Wi-Fi。实际执行可能短暂中断本机网络。此处可确认模拟修复并查看复测结果。</p>
          <button className="primary" onClick={() => onCheck(true)}>确认模拟修复并复测</button>
          <button className="secondary" onClick={() => setRepairChoice(task.id)}>暂不修复</button>
        </div>}
        {task.status === 'issue' && !repairPending && <p>已跳过本次修复。</p>}
      </div>}
    </div>
    <div className="chat-compose">
      {live&&cloudSettings&&<div className="chat-cloud-state" role="status">
        <span>{cloudActive?'云端对话已启用':cloudSettings.model_key_configured?'云端对话未启用；连接测试通过不会自动开启对话。':'未保存模型密钥，当前使用本地助手。'}</span>
        {!cloudActive&&(cloudSettings.model_key_configured?<button type="button" disabled={live.chatPending||localPending} onClick={async()=>{
          setLocalPending(true);setCloudError('');
          try {const value=await network('save_settings',{cloud_consent:true});setCloudSettings(value);setCloudActive(Boolean(value.cloud_consent&&value.model_key_configured));}
          catch {setCloudError('启用失败，请重试。');}finally{setLocalPending(false);}
        }}>允许向 DeepSeek 发送问题与脱敏数据</button>:<button type="button" onClick={()=>onNavigate?.('settings')}>配置并保存模型密钥</button>)}
        {cloudError&&<span role="alert">{cloudError}</span>}
      </div>}
      {localPending&&<p role="status">正在处理，请稍候…</p>}
      <form onSubmit={event => {
        event.preventDefault();
        submit(draft.trim());
      }} className="chat-form">
        <textarea rows={1} aria-label="描述网络问题或粘贴代理配置" placeholder={compact?"描述网络问题…":"描述网络问题或粘贴配置…"} maxLength={50000} value={draft} onChange={event => setDraft(event.target.value)} onKeyDown={event => {
          if (sendsOnEnter(event)) { event.preventDefault(); submit(draft.trim()); }
        }}/>
        {live&&<ModelPicker disabled={live.chatPending||localPending} onStatus={(active,value)=>{setCloudActive(active);setCloudSettings(value);}}/>}
        <button className="primary" disabled={!draft.trim() || live?.blocked || localPending}>发送</button>
      </form>
    </div>
  </section>;
}
