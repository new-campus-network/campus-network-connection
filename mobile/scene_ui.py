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
        if scene != 'campus':
            if previous == 'campus':
                app.mobile_settings['guard_wanted'] = app._android_guard_requested or bool(app._guard_event)
            if app._is_android(): app._stop_android_guard()
            elif app._guard_event:
                app._guard_event.cancel(); app._guard_event=None
        app.scene = scene
        app.network_cancel.set()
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
    def ask():
        prompt=question.text
        records=[r for r in app.network_records if r.get('scene')==app.scene]
        question.text=''
        def work():
            try:
                from network_tasks import answer
                from guard_service import load_profile_data_if_present
                path=os.path.join(app.user_data_dir,'model.enc' if app._is_android() else 'model.json')
                key=load_profile_data_if_present(path).get('key')
                root.log(answer(prompt,records,key,app.mobile_settings.get('cloud_consent',False)))
            except Exception: root.log('云端助手暂不可用，请使用本地网络检查与证据。')
        threading.Thread(target=work,daemon=True).start()
    def history():
        records=[r for r in app.network_records if r.get('scene')==app.scene]
        root.log(json.dumps(records[-5:],ensure_ascii=False) if records else '此场景尚无记录。')
    def clear():
        app.network_records=[];save();root.log('历史已清除。')
    for title,cb in [('发送',ask),('最近记录',history),('清空记录',clear)]:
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
    choose(app.scene)
