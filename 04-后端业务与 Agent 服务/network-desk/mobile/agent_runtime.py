"""Mobile read-only agent with explicit per-turn probe permission and user-owned proposals."""
import http.client
import json
import secrets
import ssl
import threading
import time
try:
    from privacy import redact,redact_value
except ImportError:
    from backend.privacy import redact,redact_value

class ProviderError(ValueError):
    def __init__(self,kind):self.kind=kind;super().__init__(kind)

ERROR_MESSAGES={'AUTHENTICATION':'模型鉴权失败，请核对密钥。','RATE_LIMITED':'模型服务限流，请稍后重试。','QUOTA':'模型额度不足，请检查服务账户。','NETWORK':'模型连接或响应失败。'}
MODELS=('deepseek-flash','deepseek-v4-pro')
ACTIONS={'speed':'确认互联网测速（预算2MB）','lan_setup':'填写内网地址与配对码','export_report':'导出当前场景报告','settings':'打开模型设置'}
EMPTY={'type':'object','properties':{},'additionalProperties':False}
TOOLS=[{'type':'function','function':{'name':name,'description':description,'parameters':schema}} for name,description,schema in [
    ('read_status','读取当前场景与已记录证据数量，不推断互联网正常。',EMPTY),
    ('read_evidence','读取当前场景最近3份脱敏证据。历史观测不代表当前网络。',EMPTY),
    ('start_light_diagnosis','仅在本轮用户明确允许时执行一次固定HTTPS小流量检查。',EMPTY),
    ('prepare_action','只提出用户需点击确认的计划，不执行测速、导出或修改。',{'type':'object','properties':{'action':{'enum':list(ACTIONS)}},'required':['action'],'additionalProperties':False})]]


def completion(messages,tools,model,key,cancelled):
    import certifi
    connection=http.client.HTTPSConnection('api.deepseek.com',timeout=8,context=ssl.create_default_context(cafile=certifi.where()))
    done=threading.Event()
    def interrupt():
        import socket
        while not done.wait(.05):
            if cancelled():
                try:
                    if connection.sock:connection.sock.shutdown(socket.SHUT_RDWR)
                except OSError:pass
                connection.close();return
    watcher=threading.Thread(target=interrupt,daemon=True);watcher.start()
    try:
        if cancelled():raise InterruptedError
        connection.connect()
        if cancelled():raise InterruptedError
        body=json.dumps({'model':model,'thinking':{'type':'disabled'},'max_tokens':600,'messages':messages,'tools':tools}).encode()
        connection.request('POST','/chat/completions',body=body,headers={'Authorization':'Bearer '+key,'Content-Type':'application/json'})
        response=connection.getresponse();data=response.read(131073)
        if cancelled():raise InterruptedError
        if response.status!=200:raise ProviderError({401:'AUTHENTICATION',403:'AUTHENTICATION',429:'RATE_LIMITED',402:'QUOTA'}.get(response.status,'NETWORK'))
        if len(data)>131072:raise ProviderError('NETWORK')
        return json.loads(data)['choices'][0]['message']
    finally:done.set();connection.close();watcher.join(.2)


def run_turn(question,scene,records,*,key=None,consent=False,model='deepseek-flash',diagnosis_requested=False,
             cancelled=lambda:False,diagnose=None,on_plan=lambda _text:None,provider=completion):
    if model not in MODELS:raise ValueError('Unsupported model')
    if scene not in {'home','campus'}:raise ValueError('Select scene')
    created=[];plans=[];proposals=[];permission=diagnosis_requested
    context=[row for row in records if row.get('scene')==scene][-3:]
    def plan(text):plans.append(text);on_plan(text)
    def probe():
        nonlocal permission
        if not permission:return {'error':'PERMISSION_REQUIRED'}
        if cancelled():raise InterruptedError
        permission=False;plan('检查两个固定HTTPS目标；不修改网络配置。')
        if diagnose is None:raise ValueError('Probe unavailable')
        result=dict(diagnose(cancelled),scene=scene,id=secrets.token_hex(8))
        if cancelled():raise InterruptedError
        created.append(result);context.append(result)
        return redact_value(result)
    safe=redact(question)
    if key and len(key)>=4:safe=safe.replace(key,'[REDACTED]')
    messages=[{'role':'system','content':'你是手机端网络助手。先读取证据，无证据明确说明。只使用允许的工具。历史不代表当前网络。不得索要凭据或声称已修改/修复网络。测速和导出只能提出计划，由用户点击。'},
              {'role':'user','content':safe}]
    text=None;failure_message='';source='local';deadline=time.monotonic()+55
    try:
        if key and consent:
            for _ in range(4):
                if cancelled():raise InterruptedError
                if time.monotonic()>deadline:break
                message=provider(messages,TOOLS,model,key,cancelled)
                calls=message.get('tool_calls') or []
                if not calls:
                    if isinstance(message.get('content'),str) and message['content'].strip():
                        text=redact(message['content']);source='deepseek'
                        if key:text=text.replace(key,'[REDACTED]')
                    break
                if len(calls)>4:raise ValueError('Tool budget exceeded')
                messages.append({'role':'assistant','content':message.get('content'),'tool_calls':calls})
                for call in calls:
                    if cancelled():raise InterruptedError
                    function=call.get('function',{});name=function.get('name')
                    try:
                        args=json.loads(function.get('arguments','{}'))
                        if not isinstance(args,dict):raise ValueError
                        if name in {'read_status','read_evidence','start_light_diagnosis'} and args:raise ValueError
                        if name=='read_status':result={'scene':scene,'recordCount':len(context),'systemChangesAllowed':False};plan('读取场景与任务状态。')
                        elif name=='read_evidence':result={'records':redact_value(context[-3:])};plan('读取当前场景脱敏证据。')
                        elif name=='start_light_diagnosis':result=probe()
                        elif name=='prepare_action':
                            if set(args)!={'action'} or args['action'] not in ACTIONS:raise ValueError
                            if len(proposals)>=4:raise ValueError
                            proposals.append({'id':secrets.token_hex(8),'action':args['action'],'label':ACTIONS[args['action']]})
                            result={'requiresUserConfirmation':True,'executed':False};plan('提出待确认计划：'+ACTIONS[args['action']])
                        else:result={'error':'NOT_ALLOWED'}
                    except (ValueError,TypeError):result={'error':'INVALID_INPUT'}
                    messages.append({'role':'tool','tool_call_id':call.get('id','invalid'),'content':json.dumps(result,ensure_ascii=False)})
        if cancelled():raise InterruptedError
        if permission:probe()
    except InterruptedError:
        return {'text':'本轮任务已取消。','source':'local','plans':plans,'records':created,'proposals':[],'cancelled':True}
    except (OSError,ValueError,KeyError,TypeError,IndexError) as error:
        text=None
        failure_message=ERROR_MESSAGES.get(getattr(error,'kind','NETWORK'),ERROR_MESSAGES['NETWORK'])
        if permission and not cancelled():
            try:probe()
            except (OSError,ValueError):pass
    if cancelled():return {'text':'本轮任务已取消。','source':'local','plans':plans,'records':created,'proposals':[],'cancelled':True}
    if not text:
        text=failure_message+'本地助手：'+('尚无当前场景检测证据，请允许检查或先运行网络检查。' if not context else '已读取当前场景记录。单站失败不能证明全网断网；是否恢复以同条件复测为准。')
    return {'text':text,'source':source,'plans':plans,'records':created,'proposals':proposals,'cancelled':False}


def test_model(key,model):
    from urllib.error import HTTPError
    from urllib.request import Request
    try:
        import network_tasks
    except ImportError:
        from mobile import network_tasks
    if not key:return {'connected':False,'modelAvailable':False,'message':'尚未配置密钥。'}
    if model not in MODELS:raise ValueError('Unsupported model')
    try:
        with network_tasks.opener().open(Request('https://api.deepseek.com/models',headers={'Authorization':'Bearer '+key}),timeout=8) as response:
            body=response.read(65537)
            if len(body)>65536:raise ValueError('Response limit')
            available=any(row.get('id')==model for row in json.loads(body).get('data',[]))
            return {'connected':True,'modelAvailable':available,'message':'连接成功，所选模型可用。' if available else '凭据有效，但所选模型未列出。'}
    except HTTPError as error:
        return {'connected':False,'modelAvailable':False,'message':ERROR_MESSAGES[{401:'AUTHENTICATION',403:'AUTHENTICATION',429:'RATE_LIMITED',402:'QUOTA'}.get(error.code,'NETWORK')]}
    except (OSError,ValueError):return {'connected':False,'modelAvailable':False,'message':ERROR_MESSAGES['NETWORK']}
