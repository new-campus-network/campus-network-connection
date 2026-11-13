import { useEffect, useRef, useState } from 'react';
import { invoke } from '@tauri-apps/api/core';

export const network = async (operation, payload = {}) => {
  const result = await invoke('network', { operation, payload });
  if (operation === 'save_settings') {
    window.dispatchEvent(new Event('network-settings-change'));
    if (typeof BroadcastChannel !== 'undefined') {
      const bus = new BroadcastChannel('network-settings');
      bus.postMessage('changed'); bus.close();
    }
  }
  return result;
};
export const activeTask = task => ['queued', 'running', 'cancelling'].includes(task?.state);
export const taskNames = { diagnose: '网络检查', speed: '测速', campus_auth: '校园认证', campus_guard: '校园守护',
  sharing_check: '共享出口自检', portal_discovery: '门户发现', profile_validation: '门户与网络验证' };
export const taskStates = { queued: '等待中', running: '运行中', cancelling: '正在取消', cancelled: '已取消', succeeded: '已完成', partial: '部分完成', failed: '失败' };
export const observations = { normal: '正常', abnormal: '异常', unknown: '待检测' };
export const repairActionLabels={dns_auto:'恢复自动DNS',dns_public:'使用公共DNS',disable_system_proxy:'停用系统代理',reconnect_network:'重新连接网络',restore_network:'恢复原设置'};
export const guardStates = { inactive: '未启用', running: '运行中', paused: '已暂停' };

export function useDesktopNetwork(enabled) {
  const [status, setStatus] = useState(null);
  const statusRef=useRef(null);
  const [capabilities, setCapabilities] = useState([]);
  const [task, setTask] = useState(null);
  const [history, setHistory] = useState([]);
  const [busy, setBusy] = useState(false);
  const [chatPending, setChatPending] = useState(false);
  const [agentProgress,setAgentProgress]=useState(null);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  function commitStatus(value) {statusRef.current=value;setStatus(value);setTask(previous=>previous?.sceneRevision===value.sceneRevision?previous:null);}

  async function refresh() {
    const [nextStatus, nextCapabilities] = await Promise.all([network('status'), network('capabilities')]);
    commitStatus(nextStatus);
    setCapabilities(nextCapabilities.capabilities);
  }

  useEffect(() => {
    if (enabled) refresh().catch(error => setError(String(error)));
  }, [enabled]);

  useEffect(()=>{
    if(!enabled)return;
    let current=true,reading=false;
    const poll=async()=>{if(reading)return;reading=true;try{const value=await network('activity');if(current && (!statusRef.current||value.status.sceneRevision>=statusRef.current.sceneRevision)){const changed=statusRef.current?.sceneRevision!==value.status.sceneRevision;commitStatus(value.status);if(value.task?.sceneRevision===value.status.sceneRevision)setTask(value.task);if(changed){const next=await network('capabilities');if(current&&statusRef.current?.sceneRevision===value.status.sceneRevision)setCapabilities(next.capabilities);}}}catch{/* Primary operations surface service failures. */}finally{reading=false;}};
    const timer=setInterval(poll,1500);poll();return()=>{current=false;clearInterval(timer);};
  },[enabled]);

  useEffect(() => {
    if (!task) return;
    if (!activeTask(task)) {
      setHistory(records => records.some(record => record.taskId === task.taskId) ? records : [task, ...records]);
      return;
    }
    if (busy) return;
    let current = true;
    const timer = window.setTimeout(async () => {
      try {
        const snapshot = await network('snapshot', { taskId: task.taskId });
        if (!current || snapshot.sceneRevision!==statusRef.current?.sceneRevision) return;
        if (!activeTask(snapshot)) {
          const nextStatus = await network('status');
          if (!current) return;
          commitStatus(nextStatus);
        }
        if(snapshot.sceneRevision===statusRef.current?.sceneRevision)setTask(snapshot);
      } catch (error) {
        if (current) {
          setTask(null);
          setError(String(error));
        }
      }
    }, 350);
    return () => {
      current = false;
      window.clearTimeout(timer);
    };
  }, [task, busy]);

  useEffect(()=>{
    if (!enabled || !chatPending) {setAgentProgress(null);return;}
    let current=true;
    const timer=setInterval(async()=>{
      try {
        const progress=await network('agent_progress');if(!current||progress.sceneRevision!==statusRef.current?.sceneRevision)return;
        setAgentProgress(progress);
        if(progress.taskIds?.length) {const next=await network('snapshot',{taskId:progress.taskIds[0]});if(current && next.sceneRevision===statusRef.current?.sceneRevision)setTask(next);}
      } catch { /* The chat request reports failures; progress is best effort. */ }
    },750);
    return ()=>{current=false;clearInterval(timer);};
  },[enabled,chatPending]);

  async function run(work) {
    setBusy(true);
    setError('');
    setNotice('');
    try {
      return await work();
    } catch (error) {
      if (String(error).includes('STALE_SCENE')) {
        setTask(null);
        try { await refresh(); } catch { /* Preserve the original state-change error. */ }
        setError('场景或本机服务已更新，请按当前状态重新选择操作。');
      } else setError(String(error));
    } finally {
      setBusy(false);
    }
  }

  return {
    status, task, history:history.filter(record=>record.scene===status?.scene), busy, error, notice, chatPending, agentProgress,
    cancelChat: async () => { try { await network('cancel_chat'); } catch (error) { setError(String(error)); } },
    blocked: !status || busy || activeTask(task),
    available: kind => capabilities.some(item => item.kind === kind && item.available),
    retry: () => run(refresh),
    restart: () => run(async () => {
      const result = await network('restart_backend');
      if (result) { setTask(null); commitStatus(result); await refresh(); }
    }),
    selectScene: scene => run(async () => {
      const nextStatus = await network('scene', { scene, expectedRevision: status.sceneRevision });
      setTask(null);
      commitStatus(nextStatus);
      setCapabilities([]);
      await refresh();
    }),
    start: (kind, params) => run(async () => {
      const result = await network('task', {
        kind, sceneRevision: status.sceneRevision,
        params: params ?? (kind === 'diagnose' ? { symptom: 'no_internet' } : {}),
      });
      setTask(result);
      if (!activeTask(result)) await refresh();
    }),
    retestRepair: id => run(async () => {
      setTask(await network('retest_repair',{operationId:id,sceneRevision:status.sceneRevision}));
      await refresh();
    }),
    cancel: () => run(async () => {
      setTask(await network('cancel', { taskId: task.taskId }));
      await refresh();
    }),
    ask: (prompt, diagnosisRequested, page = 'agent') => run(async () => {
      setChatPending(true);
      try {
      const reply = await network('chat', { prompt, sceneRevision: status.sceneRevision, diagnosisRequested, page, taskIds: task?.taskId ? [task.taskId] : [] });
      if (reply.taskIds.length) {
        setTask(await network('snapshot', { taskId: reply.taskIds[0] }));
        await refresh();
      }
      return reply;
      } finally { setChatPending(false); }
    }),
    approve: request => run(async () => {
      const result = await network('confirm', request);
      if (result?.taskId) setTask(result);
      else if (result?.result?.taskId) setTask(result.result);
      await refresh();
      return result;
    }),
    confirm: (action, enabled) => run(async () => {
      const result = await network('confirm', {
        action, target: 'local', params: { enabled }, sceneRevision: status.sceneRevision,
      });
      if (result) {
        setTask(result);
        if (!activeTask(result)) await refresh();
      } else {
        setNotice('已取消，未执行校园操作。');
      }
    }),
  };
}

// Confirmation acknowledges scheduling; only the matching terminal operation is success.
export async function waitOperation(result, timeoutMs=30000) {
  const id=result?.result?.operationId;
  if(!id)return result;
  const deadline=Date.now()+timeoutMs;
  while(Date.now()<deadline){
    const data=await network('proxy');
    if(data.operation?.id===id){
      if(data.operation.state==='succeeded')return result;
      if(['failed','cancelled'].includes(data.operation.state))throw new Error('操作未完成');
    }
    await new Promise(resolve=>setTimeout(resolve,250));
  }
  throw new Error('操作仍在处理中，请查看代理页面');
}
