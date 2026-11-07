import { useEffect, useState } from 'react';
import { invoke } from '@tauri-apps/api/core';

export const network = (operation, payload = {}) => invoke('network', { operation, payload });
export const activeTask = task => ['queued', 'running', 'cancelling'].includes(task?.state);
export const taskNames = { diagnose: '网络检查', speed: '测速', campus_auth: '校园认证', campus_guard: '校园守护',
  sharing_check: '共享出口自检', portal_discovery: '门户发现', profile_validation: '门户与网络验证' };
export const taskStates = { queued: '等待中', running: '运行中', cancelling: '正在取消', cancelled: '已取消', succeeded: '已完成', partial: '部分完成', failed: '失败' };
export const observations = { normal: '正常', abnormal: '异常', unknown: '待检测' };
export const repairActionLabels={dns_auto:'恢复自动DNS',dns_public:'使用公共DNS',disable_system_proxy:'停用系统代理',reconnect_network:'重新连接网络',restore_network:'恢复原设置'};
export const guardStates = { inactive: '未启用', running: '运行中', paused: '已暂停' };

export function useDesktopNetwork(enabled) {
  const [status, setStatus] = useState(null);
  const [capabilities, setCapabilities] = useState([]);
  const [task, setTask] = useState(null);
  const [history, setHistory] = useState([]);
  const [busy, setBusy] = useState(false);
  const [chatPending, setChatPending] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  async function refresh() {
    const [nextStatus, nextCapabilities] = await Promise.all([network('status'), network('capabilities')]);
    setStatus(nextStatus);
    setCapabilities(nextCapabilities.capabilities);
  }

  useEffect(() => {
    if (enabled) refresh().catch(error => setError(String(error)));
  }, [enabled]);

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
        if (!current) return;
        if (!activeTask(snapshot)) {
          const nextStatus = await network('status');
          if (!current) return;
          setStatus(nextStatus);
        }
        setTask(snapshot);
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
    status, task, history, busy, error, notice, chatPending,
    cancelChat: async () => { try { await network('cancel_chat'); } catch (error) { setError(String(error)); } },
    blocked: !status || busy || activeTask(task),
    available: kind => capabilities.some(item => item.kind === kind && item.available),
    retry: () => run(refresh),
    restart: () => run(async () => {
      const result = await network('restart_backend');
      if (result) { setTask(null); setStatus(result); await refresh(); }
    }),
    selectScene: scene => run(async () => {
      const nextStatus = await network('scene', { scene, expectedRevision: status.sceneRevision });
      setTask(null);
      setStatus(nextStatus);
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
