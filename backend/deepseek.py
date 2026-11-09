"""DeepSeek chat integration with locally enforced diagnostic tool permissions."""

import json
import re
from copy import deepcopy
import ssl
import time
from urllib.error import URLError, HTTPError
from urllib.request import HTTPRedirectHandler, HTTPSHandler, Request, build_opener

import certifi
from jsonschema import ValidationError

from backend.agent_tools import AgentTurn, AGENT_ACTIONS
from backend.privacy import redact, redact_value
from contract.mock import ContractError, ROOT, SCHEMA, TERMINAL

TOOL_LABELS={'read_status':'读取当前状态','read_capabilities':'核对可用能力','start_light_diagnosis':'执行已授权检查','read_task_evidence':'读取任务证据','prepare_report':'整理证据报告','read_history':'读取当前场景历史','read_campus':'读取校园适配状态','read_proxy':'读取代理与共享状态','prepare_action':'准备待确认操作','request_user_setup':'请求打开设置界面','read_repair_journeys':'读取处理与复测记录','propose_repair_retest':'提出关联复测计划'}

DESCRIPTIONS = {
    'read_capabilities':'读取当前场景可用能力，不能将不可用能力描述为已实现。',
    'request_user_setup':'请求用户打开档案、订阅、设备授权、模型或内网配对界面；不收集秘密，不自动修改。',
    'read_repair_journeys':'读取当前场景修复与复测关联及证据结论。动作成功不等于问题解决。',
    'propose_repair_retest':'提出复测某次已结束处理的计划；只有用户点击后才检查网络，不直接执行。',
    "prepare_action": "提出本机操作计划并预览影响；不会执行。用户必须在界面和原生窗口确认。",
    "read_proxy": "读取本机代理范围、节点组和共享运行状态，不包含订阅凭据或设备IP。",
    "read_history": "读取当前场景最近5个任务与相同测试条件的对照，作为分析依据。",
    "read_campus": "读取校园档案数量、认证可用性和守护状态，不包含账号密码。",
    "read_status": "读取当前场景、场景版本和最近一次本机网络观察。",
    "start_light_diagnosis": "在用户授权本轮检测时，发起低流量本机网络检查。",
    "read_task_evidence": "读取当前轮次授权任务的脱敏证据和下一步。",
    "prepare_report": "整理已完成任务的脱敏诊断报告。",
}


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


SUPPORTED_MODELS=("deepseek-flash","deepseek-v4-pro")


def complete(key, messages, tools, model="deepseek-flash"):
    if model not in SUPPORTED_MODELS:raise ValueError("Unsupported model")
    request = Request(
        "https://api.deepseek.com/chat/completions",
        data=json.dumps({
            "model": model, "thinking": {"type": "disabled"},
            "max_tokens": 600, "messages": messages, "tools": tools,
        }).encode(),
        headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"},
    )
    tls = HTTPSHandler(context=ssl.create_default_context(cafile=certifi.where()))
    with build_opener(NoRedirect(), tls).open(request, timeout=15) as response:
        return json.load(response)["choices"][0]["message"]


def expanded_schema(value):
    if isinstance(value, dict):
        if '$ref' in value:
            return expanded_schema(SCHEMA['$defs'][value['$ref'].split('/')[-1]])
        return {key: expanded_schema(item) for key, item in value.items()}
    if isinstance(value, list):
        return [expanded_schema(item) for item in value]
    return value


def model_completion(key, messages, tools, cancelled, timeout, model="deepseek-flash"):
    from backend.process import run_worker
    return run_worker('model', {'key':key, 'messages':messages, 'tools':tools, 'model':model}, cancelled, timeout)


def _chat_impl(service, prompt, *, key=None, diagnosis_requested=False, task_ids=(), scene_revision=None,
         cancelled=lambda:False, on_turn=None, page_context="agent", disabled_reason="NOT_CONFIGURED"):
    with service.condition:
        if scene_revision is not None:
            service.check_revision(scene_revision)
        supplied_cancel=cancelled
        captured_revision=service.revision
        cancelled=lambda:supplied_cancel() or service.revision!=captured_revision
        turn = AgentTurn(service, diagnosis_requested=diagnosis_requested, task_ids=task_ids,cancelled=cancelled)
        selected_model=service.store.get("model","deepseek-flash")
    if on_turn: on_turn(turn)
    # Direct API callers receive the same credential boundary as the desktop composer.
    if re.search(r'(?im)(?:\b(?:vless|hy2|hysteria2|ss|vmess|trojan|socks5)://|^\s*(?:proxies|proxy-providers|password|uuid)\s*:|https?://[^\s/]+:[^\s/]+@)',prompt) or (re.search(r'https://',prompt) and re.search(r'导入|订阅|代理|clash',prompt,re.I)):
        return {'text':'检测到代理配置信息，未发送云端。请使用对话框本机导入或打开代理设置。','source':'local','evidenceIds':[],'taskIds':[],'proposals':[],
                'navigationRequests':[{'page':'proxy','label':'打开本机代理导入'}],'retestRequests':[],'toolTrace':[]}
    deadline=time.monotonic()+60
    status = turn.call("read_status", {})
    evidence_ids = set()
    safe_prompt=redact(prompt)
    known=[key or '',service.proxy.lan_server.code or '']
    if service.guard:known.append(service.guard.profile.get('password',''))
    for value in known:
        if len(value)>=4:safe_prompt=safe_prompt.replace(value,'[REDACTED]')
    provider_error=disabled_reason
    if selected_model not in SUPPORTED_MODELS:
        key=None;provider_error="MODEL_UNAVAILABLE"
    messages = [
        {"role": "system", "content": (
            "你是本机网络助手。先用工具获取状态。用户授权检测时可发起诊断并读取证据。"
            "使用证据 ID 引用检测，区分观察与推测。只有应用本身可以执行修复。"
            f"当前 sceneRevision 为 {status['sceneRevision']}；页面 {page_context}。"
            f"本轮已授权任务ID为 {json.dumps(sorted(turn.task_ids))}。报告或任务证据必须使用这些ID或本轮新建ID，不要猜测任务ID。"
        )},
        {"role": "user", "content": safe_prompt},
    ]
    # Advertise exactly the allowed proposal actions, rather than all business API actions.
    proposal_schema=deepcopy(SCHEMA['$defs']['AgentActionProposal'])
    proposal_schema['oneOf']=[branch for branch in proposal_schema['oneOf'] if branch['properties']['action'].get('const') in AGENT_ACTIONS or bool(set(branch['properties']['action'].get('enum',[])) & AGENT_ACTIONS)]
    catalog = json.loads((ROOT / "agent-tools.json").read_text(encoding="utf-8"))
    tools = [
        {"type": "function", "function": {
            "name": entry["name"], "description": DESCRIPTIONS[entry["name"]],
            "parameters": expanded_schema(proposal_schema if entry["name"]=="prepare_action" else SCHEMA["$defs"][entry["inputSchema"]["$ref"].split("/")[-1]]),
        }}
        for entry in catalog["tools"]
        if status["scene"] in entry["scenes"] and (diagnosis_requested or entry["name"] != "start_light_diagnosis")
    ]
    if key:
        try:
            for _ in range(6):
                if cancelled() or time.monotonic() >= deadline:break
                turn.call("read_status",{})
                turn.phase="等待模型响应"
                message = model_completion(key, messages, tools, cancelled, min(20, max(.1,deadline-time.monotonic())), model=selected_model)
                if message.get('_provider_error'):
                    provider_error=message['_provider_error'];break
                calls = message.get("tool_calls") or []
                if not calls:
                    answer = message.get("content")
                    if isinstance(answer, str) and answer.strip():
                        turn.call("read_status", {})
                        return {"text": redact(answer), "source": "deepseek", "evidenceIds": sorted(evidence_ids),
                                "taskIds": sorted(turn.task_ids), "proposals": turn.proposals,"navigationRequests":turn.navigation_requests,"retestRequests":turn.retest_requests,"toolTrace":turn.tool_trace}
                    break
                messages.append({"role": "assistant", "content": message.get("content"), "tool_calls": calls})
                if len(calls)>8:raise ValueError("Tool budget exceeded")
                for call in calls:
                    if cancelled():raise InterruptedError
                    if time.monotonic()>=deadline:raise TimeoutError("Agent deadline exceeded")
                    try:
                        function = call["function"]
                        name = function["name"]
                        turn.phase=TOOL_LABELS.get(name,"检查工具权限")
                        result = turn.call(name, json.loads(function["arguments"]))
                        if name == "start_light_diagnosis":
                            task_id = result["taskId"]
                            with service.condition:
                                service.condition.wait_for(
                                    lambda: service.revision != turn.revision
                                    or cancelled() or service.get_task(task_id)["state"] in TERMINAL,
                                    timeout=min(16,max(0,deadline-time.monotonic())),
                                )
                            result = turn.call("read_task_evidence", {"taskId": task_id})
                        evidence_ids.update(item["evidenceId"] for item in result.get("evidence", []))
                    except ContractError as error:
                        result = {"error": error.code}
                    except (ValueError, ValidationError):
                        result = {"error": "INVALID_INPUT"}
                    outcome='rejected' if result.get('error') else 'proposed' if result.get('requiresUserAction') or result.get('requiresUserConfirmation') else 'running' if result.get('state') in {'running','queued'} else 'completed'
                    item={'tool':name if name in DESCRIPTIONS else 'unsupported_tool','label':TOOL_LABELS.get(name,'不支持的工具'),'outcome':outcome}
                    turn.tool_trace.append(item)
                    service.store.event(service.scene,'agent_tool',item)
                    messages.append({"role": "tool", "tool_call_id": call["id"],
                                     "content": json.dumps(redact_value(result), ensure_ascii=False)})
        except InterruptedError:
            pass
        except (URLError, TimeoutError, RuntimeError, ValueError, KeyError, IndexError, TypeError):
            provider_error='NETWORK_OR_RESPONSE'
    if cancelled():
        return {'text':'本轮助手任务已取消。','source':'local','evidenceIds':[],'taskIds':[],'proposals':[]}
    status = turn.call("read_status", {})
    if turn.diagnosis_requested:
        turn.call("start_light_diagnosis", {
            "sceneRevision": status["sceneRevision"], "params": {"symptom": "no_internet"},
        })
    summary = {"unknown": "当前网络状态尚未检测。", "normal": "最近一次外网检测正常。",
               "abnormal": "最近一次外网检测异常。"}
    reasons={'NOT_CONFIGURED':'当前使用本地助手，尚未配置可用模型。','CONSENT_REQUIRED':'云端发送已关闭，当前使用本地助手。','AUTHENTICATION':'模型鉴权失败，请检查密钥。','RATE_LIMITED':'模型服务限流，请稍后重试。','NETWORK_OR_RESPONSE':'模型连接或响应失败，已切换本地助手。','QUOTA':'模型额度不足，请检查服务账户。','MODEL_UNAVAILABLE':'所选模型不受支持或不可用，请在设置中重新选择。'}
    return {"text": reasons.get(provider_error,'模型暂不可用。') + summary[status["connection"]], "source": "local",
            "evidenceIds": sorted(evidence_ids), "taskIds": sorted(turn.task_ids), "proposals": turn.proposals,"navigationRequests":turn.navigation_requests,"retestRequests":turn.retest_requests,"toolTrace":turn.tool_trace}


def chat(service,prompt,**kwargs):
    try:return _chat_impl(service,prompt,**kwargs)
    except InterruptedError:
        return {'text':'本轮助手任务已取消。','source':'local','evidenceIds':[],'taskIds':[],'proposals':[],'navigationRequests':[],'retestRequests':[]}


def test_connection(key,model="deepseek-flash"):
    if model not in SUPPORTED_MODELS:return {"connected":False,"modelAvailable":False,"message":"所选模型不受支持，请重新选择。"}
    request = Request('https://api.deepseek.com/models', headers={'Authorization':'Bearer '+key})
    tls = HTTPSHandler(context=ssl.create_default_context(cafile=certifi.where()))
    try:
        with build_opener(NoRedirect(), tls).open(request, timeout=8) as response:
            data = json.loads(response.read(65536))
            supported = any(row.get('id') == model for row in data.get('data', []))
            return {'connected': True, 'modelAvailable': supported,
                    'message': '连接成功。' if supported else '凭据有效，但服务未列出配置的模型，请检查模型可用性。'}
    except HTTPError as error:
        return {'connected':False, 'modelAvailable':False, 'message':'服务拒绝凭据或访问权限。' if error.code in {401,403} else '模型服务暂不可用。'}
    except (URLError, TimeoutError, ValueError):
        return {'connected':False,'modelAvailable':False,'message':'连接失败，请检查网络后重试。'}
