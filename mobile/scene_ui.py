"""Dual-scene mobile workspace; legacy campus widgets stay behind campus gate."""
import json
import os
import threading
from kivy.clock import Clock
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.textinput import TextInput
from kivy.uix.label import Label


def attach(root, app, font):
    app.scene = 'unselected'
    app.scene_revision=0
    app.network_cancel = threading.Event()
    app.network_busy = False
    app.network_records = []
    app.mobile_settings = {}
    app.workspace_path = os.path.join(app.user_data_dir, 'workspace.json')
    try:
        with open(app.workspace_path, encoding='utf-8') as stream:
            saved = json.load(stream)
        app.scene = saved.get('scene', 'unselected')
        app.mobile_settings = saved.get('settings', {})
        app.network_records = saved.get('records', [])[-100:]
    except (OSError, ValueError):
        pass
    if app.scene not in {'home','campus'}:
        app.scene = 'unselected'
    def save():
        from guard_service import write_profile
        write_profile(app.workspace_path, {'scene':app.scene, 'settings':app.mobile_settings,
                      'records':app.network_records if app.mobile_settings.get('history') else []})
    app.save_workspace = save
    toolbar = BoxLayout(size_hint_y=None,height=44,spacing=6)
    def choose(scene):
        previous = app.scene
        if scene!=previous:app.scene_revision+=1
        if scene != 'campus':
            if previous == 'campus':
                app.mobile_settings['guard_wanted'] = app._android_guard_requested or bool(app._guard_event)
            if app._is_android(): app._stop_android_guard()
            elif app._guard_event:
                app._guard_event.cancel(); app._guard_event=None
        app.scene = scene
        app.network_cancel.set()
        if hasattr(app,'agent_proposal_row'):app.agent_proposal_row.clear_widgets()
        for widget, height in root.campus_widgets:
            widget.disabled = scene != 'campus'
            widget.opacity = 1 if scene == 'campus' else 0
            widget.height = height if scene == 'campus' else 0
            widget.size_hint_y = None
        root.lbl_env.text = '校园场景' if scene == 'campus' else ('家庭场景：仅检查当前网络，不执行校园认证' if scene=='home' else '请选择使用场景')
        save()
        if scene == 'campus' and previous != 'campus' and app.mobile_settings.get('guard_wanted') and app._is_android():
            try:
                from guard_service import load_profile_data_if_present
                data = load_profile_data_if_present(app._cfg_path)
                if data.get('network_binding') and app._network_binding() == data['network_binding']:
                    app._request_notification_permission(app._start_android_guard)
                else:
                    root.log('校园守护意图已保留；当前网络不匹配，请回到原校园网后重试。')
            except Exception:
                root.log('守护恢复需重新验证网络与凭据。')
    app.choose_scene = choose
    for scene, title in [('campus','校园网'),('home','家庭 Wi-Fi')]:
        button=Button(text=title,font_name=font)
        button.bind(on_release=lambda _button, s=scene: choose(s))
        toolbar.add_widget(button)
    root.add_widget(toolbar,index=len(root.children))
    controls=BoxLayout(size_hint_y=None,height=46,spacing=4)
    def run(kind):
        if app.network_busy:
            root.log('已有检测运行中，请等待或取消。'); return
        app.network_cancel = threading.Event()
        cancel=app.network_cancel
        scene=app.scene
        app.network_busy=True
        lan_params=(lan_url.text.strip(),lan_code.text.strip()) if kind=='lan_speed' else None
        if lan_params:lan_code.text=''
        root.log('计划：'+('检查两个独立 HTTPS 目标 → 汇总观测' if kind=='diagnose' else '内网配对 → 下载/上传/延迟；预算2MB，可取消' if kind=='lan_speed' else '下载/上传测速 → 记录条件（载荷约1.2MB，预算2MB）'))
        def work():
            try:
                import network_tasks
                result=network_tasks.lan_speed(cancel.is_set,*lan_params) if lan_params else getattr(network_tasks,kind)(cancel.is_set)
                def done(_dt):
                    if cancel.is_set() or app.scene!=scene:
                        root.log('任务已取消，结果未归入当前场景。'); return
                    result['scene']=scene
                    app.network_records.append(result)
                    app.network_records=app.network_records[-100:]
                    save(); root.log(json.dumps(result,ensure_ascii=False))
                Clock.schedule_once(done)
            except InterruptedError: root.log('检测已取消。')
            except Exception as error: root.log('检测未完成：'+type(error).__name__+'；网络或系统能力受限。')
            finally: Clock.schedule_once(lambda _dt: setattr(app,'network_busy',False))
        threading.Thread(target=work,daemon=True).start()
    for title,callback in [('检查网络',lambda:run('diagnose')),('测速约1.2MB',lambda:run('speed')),('取消',lambda:app.network_cancel.set())]:
        button=Button(text=title,font_name=font)
        button.bind(on_release=lambda _button, cb=callback:cb());controls.add_widget(button)
    root.add_widget(controls,index=1)
    lan_row=BoxLayout(size_hint_y=None,height=48,spacing=4)
    lan_url=TextInput(hint_text='内网测速地址 http://192.168.x.x:端口',multiline=False,font_name=font)
    lan_code=TextInput(hint_text='配对码',password=True,multiline=False,font_name=font)
    lan_button=Button(text='内网测速2MB',font_name=font)
    lan_button.bind(on_release=lambda *_:run('lan_speed'))
    for item in (lan_url,lan_code,lan_button):lan_row.add_widget(item)
    root.add_widget(lan_row,index=1)
    root.add_widget(Label(text='电脑端先开启内网测速服务；可信局域网使用，HTTP往返延迟不代表ICMP丢包。',font_name=font,size_hint_y=None,height=42),index=1)
    question=TextInput(hint_text='向本地/云端网络助手提问',multiline=False,size_hint_y=None,height=42,font_name=font)
    root.add_widget(question,index=1)
    actions=BoxLayout(size_hint_y=None,height=44)
    proposal_row=BoxLayout(orientation="vertical",size_hint_y=None,height=0,spacing=4)
    proposal_row.bind(minimum_height=proposal_row.setter("height"))
    app.agent_proposal_row=proposal_row
    root.add_widget(proposal_row,index=1)
    def confirm_proposal(proposal):
        if proposal.get('scene')!=app.scene or proposal.get('revision')!=app.scene_revision:
            root.log('场景已变化，请重新生成计划。');return
        if proposal['action']=='settings':
            root.log('请在下方模型选择与密钥设置中完成配置。');return
        if proposal['action']=='lan_setup':
            lan_url.focus=True;root.log('请在内网测速栏填写地址和配对码，不向模型发送配对码。');return
        from kivy.uix.popup import Popup
        panel=BoxLayout(orientation='vertical')
        panel.add_widget(Label(text=proposal['label'],font_name=font))
        buttons=BoxLayout(size_hint_y=None,height=48)
        popup=Popup(title='确认助手计划',content=panel,size_hint=(.9,.35))
        def execute(*_):
            popup.dismiss()
            if proposal.get('scene')!=app.scene or proposal.get('revision')!=app.scene_revision:
                root.log('确认已过期，请重新生成计划。');return
            if proposal['action']=='speed':run('speed')
            elif proposal['action']=='export_report':
                from report_export import export_report
                export_report(app,root)
        yes=Button(text='确认',font_name=font);yes.bind(on_release=execute)
        no=Button(text='取消',font_name=font);no.bind(on_release=lambda *_:popup.dismiss())
        buttons.add_widget(yes);buttons.add_widget(no);panel.add_widget(buttons);popup.open()
    def ask(allow_probe=False):
        if app.network_busy:root.log('已有任务运行，请等待或取消。');return
        prompt=question.text;question.text=''
        records=[dict(r) for r in app.network_records if r.get('scene')==app.scene]
        scene=app.scene;revision=app.scene_revision;settings_snapshot=dict(app.mobile_settings)
        app.network_cancel=threading.Event();cancel=app.network_cancel;app.network_busy=True
        proposal_row.clear_widgets()
        def work():
            try:
                from agent_runtime import run_turn
                import network_tasks
                from guard_service import load_profile_data_if_present
                path=os.path.join(app.user_data_dir,'model.enc' if app._is_android() else 'model.json')
                key=load_profile_data_if_present(path).get('key')
                result=run_turn(prompt,scene,records,key=key,consent=settings_snapshot.get('cloud_consent',False),
                    model=settings_snapshot.get('model','deepseek-flash'),diagnosis_requested=allow_probe,
                    cancelled=cancel.is_set,diagnose=network_tasks.diagnose,on_plan=lambda text:root.log('计划：'+text))
                def done(_dt):
                    if app.scene!=scene or app.scene_revision!=revision:root.log('场景已变化，结果未写入新场景。');return
                    app.network_records=(app.network_records+result['records'])[-100:];save()
                    if cancel.is_set():root.log('本轮已取消；已完成的授权检查保留，不执行待确认计划。');return
                    root.log('助手解释（未修改系统网络设置）：'+result['text'])
                    for proposal in result['proposals']:
                        proposal={**proposal,'scene':scene,'revision':revision}
                        button=Button(text=proposal['label'],font_name=font,size_hint_y=None,height=44)
                        button.bind(on_release=lambda _b,p=proposal:confirm_proposal(p));proposal_row.add_widget(button)
                Clock.schedule_once(done)
            except Exception:root.log('助手暂不可用，未执行系统修改；可使用网络检查。')
            finally:Clock.schedule_once(lambda _dt:setattr(app,'network_busy',False))
        threading.Thread(target=work,daemon=True).start()
    def history():
        records=[r for r in app.network_records if r.get('scene')==app.scene]
        root.log(json.dumps(records[-5:],ensure_ascii=False) if records else '此场景尚无记录。')
    def clear():
        app.network_records=[];save();root.log('历史已清除。')
    for title,cb in [('发送',lambda:ask(False)),('询问并允许检查',lambda:ask(True)),('最近记录',history),('清空记录',clear)]:
        b=Button(text=title,font_name=font);b.bind(on_release=lambda _b,f=cb:f());actions.add_widget(b)
    root.add_widget(actions,index=1)
    def export():
        from report_export import export_report
        export_report(app,root)
    export_button=Button(text='导出当前场景脱敏报告',font_name=font,size_hint_y=None,height=42)
    export_button.bind(on_release=lambda *_:export())
    root.add_widget(export_button,index=1)
    settings=BoxLayout(size_hint_y=None,height=42)
    key_input=TextInput(hint_text='DeepSeek Key（系统保护）',password=True,multiline=False,font_name=font)
    settings.add_widget(key_input)
    def model_save():
        from guard_service import write_profile
        if not app._is_android():
            root.log('开发预览不保存密钥，请在 Android 设备使用系统密钥库。');return
        try:
            write_profile(os.path.join(app.user_data_dir,'model.enc'),{'key':key_input.text})
            key_input.text='';root.log('模型密钥已由 Android Keystore 保护。')
        except Exception:root.log('密钥保存失败，未启用云端。')
    button=Button(text='保存/清空密钥',font_name=font);button.bind(on_release=lambda *_:model_save());settings.add_widget(button)
    root.add_widget(settings,index=1)
    toggles=BoxLayout(size_hint_y=None,height=42)
    for name,title in [('cloud_consent','上传脱敏证据'),('history','保存历史')]:
        button=Button(text=title+('：开' if app.mobile_settings.get(name) else '：关'),font_name=font)
        def toggle(button,n=name,t=title):
            app.mobile_settings[n]=not app.mobile_settings.get(n,False)
            button.text=t+('：开' if app.mobile_settings[n] else '：关')
            if n=='history' and not app.mobile_settings[n]:app.network_records=[]
            save()
        button.bind(on_release=toggle);toggles.add_widget(button)
    root.add_widget(toggles,index=1)
    from kivy.uix.spinner import Spinner
    model_picker=Spinner(text=app.mobile_settings.get('model','deepseek-flash'),values=('deepseek-flash','deepseek-v4-pro'),font_name=font,size_hint_y=None,height=42)
    def choose_model(_widget,value):
        app.mobile_settings['model']=value;save()
    model_picker.bind(text=choose_model)
    root.add_widget(model_picker,index=1)
    def model_test():
        if app.network_busy:root.log('请先等待当前任务结束或取消。');return
        if not app.mobile_settings.get('cloud_consent',False):root.log('请先允许云端连接；连接测试不上传检测记录。');return
        selected=app.mobile_settings.get('model','deepseek-flash')
        def work():
            try:
                from agent_runtime import test_model
                from guard_service import load_profile_data_if_present
                path=os.path.join(app.user_data_dir,'model.enc' if app._is_android() else 'model.json')
                result=test_model(load_profile_data_if_present(path).get('key'),selected);root.log(result['message'])
            except Exception:root.log('模型连接未确认，请检查设置和网络。')
        threading.Thread(target=work,daemon=True).start()
    model_test_button=Button(text='测试所选模型连接（不上传检测记录）',font_name=font,size_hint_y=None,height=42)
    model_test_button.bind(on_release=lambda *_:model_test());root.add_widget(model_test_button,index=1)
    choose(app.scene)
