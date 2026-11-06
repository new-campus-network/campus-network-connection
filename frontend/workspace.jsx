import React, { useState } from 'react';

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
    ['通知与后台运行', '配置通知、托盘和开机自启。'],
    ['档案与凭据', '导入或导出档案，管理本机受保护的凭据。'],
    ['历史与更新', '管理历史清理、应用更新和版本信息。'],
    ['首次使用与支持检查', '查看平台、权限、网络适配及可用能力。'],
  ],
  agent: [
    ['计划与操作确认', '展示检查计划、证据和建议。涉及节点切换、共享或授权时，先预览目标与影响，再请求确认。'],
    ['执行与回顾', '查看操作进度，取消任务，复测并整理脱敏报告。'],
  ],
};

export function FeatureSections({ page, campus }) {
  return <div className="feature-grid">
    {modules[page]?.map(([title, description]) => <section className="panel feature-section" key={title}>
      <div className="panel-head"><h2>{title}</h2><span className="badge">待接入</span></div>
      <p>{page === 'diagnosis' && !campus && title === '按症状检查'
        ? '频繁掉线、慢或卡顿、部分网站异常。' : description}</p>
    </section>)}
  </div>;
}

export function AgentChat({ context, latestResult, onCheck }) {
  const [draft, setDraft] = useState('');
  const [messages, setMessages] = useState([]);

  function send(event) {
    event.preventDefault();
    const question = draft.trim();
    if (!question) return;
    const reply = latestResult
      ? `当前场景的最近检查结果为「${latestResult}」。可以打开检查与修复查看证据，或重新运行检查。`
      : '当前场景还没有检查结果。可以先运行一次网络检查，再回来查看诊断结果。';
    setMessages(previous => [...previous, { question, reply }]);
    setDraft('');
  }

  return <section className="panel agent-chat">
    <div className="panel-head"><h2>Agent 对话</h2><span className="badge">规则演示</span></div>
    <p>当前上下文 · {context}</p>
    <div className="chat-log" role="log" aria-label="助手对话">
      <p>可以描述遇到的网络问题，或运行一次检查，让助手参考当前场景的结果。</p>
      {messages.map(({ question, reply }, index) => <React.Fragment key={index}>
        <p className="chat-user"><strong>你</strong> {question}</p>
        <p><strong>网络助手</strong> {reply}</p>
      </React.Fragment>)}
    </div>
    <form onSubmit={send} className="chat-form">
      <input aria-label="描述网络问题" placeholder="例如：网页打不开，先检查哪里？" value={draft} onChange={event => setDraft(event.target.value)}/>
      <button className="primary" disabled={!draft.trim()}>发送</button>
    </form>
    <button className="secondary" onClick={onCheck}>查看或运行网络检查</button>
  </section>;
}
