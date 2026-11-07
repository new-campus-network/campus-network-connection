"""Export a redacted report through Android's user-selected document URI."""
import json


def report_text(scene, records):
    from privacy import redact_value
    return json.dumps({'product':'个人网络助手','scene':scene,
                       'records':redact_value([r for r in records if r.get('scene')==scene])},
                      ensure_ascii=False,indent=2)


def export_report(app, root):
    if not app._is_android():
        root.log('报告导出使用 Android 系统文件选择器；请在设备上运行。');return
    if getattr(app,'report_export_pending',False):
        root.log('请先完成或取消当前文件选择。');return
    from android import activity
    from jnius import autoclass
    from kivy.clock import Clock
    Intent=autoclass('android.content.Intent')
    PythonActivity=autoclass('org.kivy.android.PythonActivity')
    report=report_text(app.scene,list(app.network_records))
    request_code=7412
    def result(code,status,data):
        if code!=request_code:return
        activity.unbind(on_activity_result=result)
        app.report_export_pending=False
        if status!=-1 or data is None:
            Clock.schedule_once(lambda _dt:root.log('报告导出已取消。'));return
        try:
            uri=data.getData()
            if uri is None:raise ValueError('No destination')
            stream=PythonActivity.mActivity.getContentResolver().openOutputStream(uri,'wt')
            if stream is None:raise OSError('Cannot open destination')
            writer=autoclass('java.io.OutputStreamWriter')(stream,'UTF-8')
            try:writer.write(report);writer.flush()
            finally:writer.close()
            message='脱敏报告已导出到所选文件。'
        except Exception:message='报告导出失败，请重新选择可写入的位置。'
        Clock.schedule_once(lambda _dt:root.log(message))
    activity.bind(on_activity_result=result)
    app.report_export_pending=True
    intent=Intent(Intent.ACTION_CREATE_DOCUMENT)
    intent.addCategory(Intent.CATEGORY_OPENABLE)
    intent.setType('application/json')
    intent.putExtra(Intent.EXTRA_TITLE,'network-report.json')
    try:PythonActivity.mActivity.startActivityForResult(intent,request_code)
    except Exception:
        activity.unbind(on_activity_result=result);app.report_export_pending=False
        root.log('系统文件选择器不可用，报告未导出。')
