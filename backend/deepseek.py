"""DeepSeek chat integration with locally enforced diagnostic tool permissions."""

import json
import ssl
import time
from urllib.error import URLError, HTTPError
from urllib.request import HTTPRedirectHandler, HTTPSHandler, Request, build_opener

import certifi
from jsonschema import ValidationError

from backend.agent_tools import AgentTurn
from backend.privacy import redact, redact_value
from contract.mock import ContractError, ROOT, SCHEMA, TERMINAL

DESCRIPTIONS = {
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


def complete(key, messages, tools):
    request = Request(
        "https://api.deepseek.com/chat/completions",
        data=json.dumps({
            "model": "deepseek-flash", "thinking": {"type": "disabled"},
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


def model_completion(key, messages, tools, cancelled, timeout):
    from backend.process import run_worker
    return run_worker('model', {'key':key, 'messages':messages, 'tools':tools}, cancelled, timeout)


def chat(service, prompt, *, key=None, diagnosis_requested=False, task_ids=(), scene_revision=None,
         cancelled=lambda:False, on_turn=None, page_context="agent", disabled_reason="NOT_CONFIGURED"):
    with service.condition:
        if scene_revision is not None:
            service.check_revision(scene_revision)
        turn = AgentTurn(service, diagnosis_requested=diagnosis_requested, task_ids=task_ids)
    if on_turn: on_turn(turn)
    deadline=time.monotonic()+60
    status = turn.call("read_status", {})
    evidence_ids = set()
    safe_prompt=redact(prompt)
    known=[key or '',service.proxy.lan_server.code or '']
    if service.guard:known.append(service.guard.profile.get('password',''))
    for value in known:
        if len(value)>=4:safe_prompt=safe_prompt.replace(value,'[REDACTED]')
    provider_error=disabled_reason
    messages = [
        {"role": "system", "content": (
            "你是本机网络助手。先用工具获取状态。用户授权检测时可发起诊断并读取证据。"
            "使用证据 ID 引用检测，区分观察与推测。只有应用本身可以执行修复。"
            f"当前 sceneRevision 为 {status['sceneRevision']}；页面 {page_context}。"
        )},
        {"role": "user", "content": safe_prompt},
    ]
    catalog = json.loads((ROOT / "agent-tools.json").read_text(encoding="utf-8"))
    tools = [
        {"type": "function", "function": {
            "name": entry["name"], "description": DESCRIPTIONS[entry["name"]],
            "parameters": expanded_schema(SCHEMA["$defs"][entry["inputSchema"]["$ref"].split("/")[-1]]),
        }}
        for entry in catalog["tools"]
        if diagnosis_requested or entry["name"] != "start_light_diagnosis"
    ]
    if key:
        try:
            for _ in range(6):
                if cancelled() or time.monotonic() >= deadline:break
                message = model_completion(key, messages, tools, cancelled, min(20, max(.1,deadline-time.monotonic())))
                if message.get('_provider_error'):
                    provider_error=message['_provider_error'];break
                calls = message.get("tool_calls") or []
                if not calls:
                    answer = message.get("content")
                    if isinstance(answer, str) and answer.strip():
                        turn.call("read_status", {})
                        return {"text": redact(answer), "source": "deepseek", "evidenceIds": sorted(evidence_ids),
                                "taskIds": sorted(turn.task_ids), "proposals": turn.proposals}
                    break
                messages.append({"role": "assistant", "content": message.get("content"), "tool_calls": calls})
                for call in calls:
                    try:
                        function = call["function"]
                        name = function["name"]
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
    reasons={'NOT_CONFIGURED':'当前使用本地助手，尚未配置可用模型。','CONSENT_REQUIRED':'云端发送已关闭，当前使用本地助手。','AUTHENTICATION':'模型鉴权失败，请检查密钥。','RATE_LIMITED':'模型服务限流，请稍后重试。','NETWORK_OR_RESPONSE':'模型连接或响应失败，已切换本地助手。'}
    return {"text": reasons.get(provider_error,'模型暂不可用。') + summary[status["connection"]], "source": "local",
            "evidenceIds": sorted(evidence_ids), "taskIds": sorted(turn.task_ids), "proposals": turn.proposals}


def test_connection(key):
    request = Request('https://api.deepseek.com/models', headers={'Authorization':'Bearer '+key})
    tls = HTTPSHandler(context=ssl.create_default_context(cafile=certifi.where()))
    try:
        with build_opener(NoRedirect(), tls).open(request, timeout=8) as response:
            data = json.loads(response.read(65536))
            supported = any(row.get('id') == 'deepseek-flash' for row in data.get('data', []))
            return {'connected': True, 'modelAvailable': supported,
                    'message': '连接成功。' if supported else '凭据有效，但服务未列出配置的模型，请检查模型可用性。'}
    except HTTPError as error:
        return {'connected':False, 'modelAvailable':False, 'message':'服务拒绝凭据或访问权限。' if error.code in {401,403} else '模型服务暂不可用。'}
    except (URLError, TimeoutError, ValueError):
        return {'connected':False,'modelAvailable':False,'message':'连接失败，请检查网络后重试。'}
