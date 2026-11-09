"""Native macOS/Windows acceptance host for the G0 service."""

import os
import queue
import secrets
import threading
import tkinter as tk
from tkinter import messagebox, ttk

from backend.campus import load_guard, sign_confirmation
from backend.deepseek import chat
from backend.service import NetworkService, TERMINAL
from contract.mock import ContractError, validate


def confirm_action(service, action, enabled, ask):
    with service.condition:
        request = {"action": action, "target": "local", "params": {"enabled": enabled},
                   "sceneRevision": service.revision}
        validate("PreviewRequest", request)
        preview = service.preview_guard(request)
    if not ask(preview["impact"]):
        return None
    body = {"previewId": preview["previewId"],
            "confirmation": sign_confirmation(service.confirmation_key, preview["previewId"]),
            "idempotencyKey": secrets.token_hex(16)}
    with service.condition:
        return service.execute_guard(body)["taskId"]


def main():
    key = os.environ.pop("DEEPSEEK_API_KEY", None)
    allow_http = os.environ.pop("CNM_ALLOW_LEGACY_CAMPUS_HTTP", "") == "1"
    guard = load_guard(allow_legacy_http=allow_http)
    service = NetworkService(guard, secrets.token_bytes(32))
    root = tk.Tk()
    root.title("个人网络助手 · 后端验收")
    panel = ttk.Frame(root, padding=12)
    panel.pack(fill="both", expand=True)
    output = tk.Text(panel, width=72, height=18, state="disabled", wrap="word")
    output.pack(fill="both", expand=True)
    prompt = ttk.Entry(panel)
    prompt.pack(fill="x", pady=8)
    results = queue.Queue()

    def show(value):
        output.configure(state="normal")
        output.insert("end", str(value) + "\n")
        output.see("end")
        output.configure(state="disabled")

    def poll():
        while not results.empty():
            show(results.get_nowait())
        root.after(150, poll)

    def background(work):
        def run():
            try:
                work()
            except ContractError as error:
                results.put(error.code)
            except Exception:
                results.put("操作失败。")
        threading.Thread(target=run, daemon=True).start()

    def watch(task_id):
        with service.condition:
            task = service.get_task(task_id)
            service.condition.wait_for(lambda: task["state"] in TERMINAL, timeout=120)
            service.check_revision(task["sceneRevision"])
            results.put({"state": task["state"], "evidence": task["evidence"]})

    def ask_model(diagnosis_requested):
        message = prompt.get().strip() or (
            "请检测本机网络并说明结果。" if diagnosis_requested else "当前网络状态怎样？"
        )

        def work():
            result = chat(service, message, key=key, diagnosis_requested=diagnosis_requested)
            results.put(result["text"])
            for task_id in result["taskIds"]:
                watch(task_id)

        background(work)

    def select_scene(scene):
        with service.condition:
            service.route("PUT", "/v1/scene", {"scene": scene, "expectedRevision": service.revision})
        show("当前场景 " + scene)

    def action(kind, enabled):
        try:
            task_id = confirm_action(
                service, kind, enabled,
                lambda impact: messagebox.askyesno("确认网络操作", impact, parent=root),
            )
        except ContractError as error:
            show(error.code)
            return
        if task_id:
            background(lambda: watch(task_id))

    def measure():
        try:
            with service.condition:
                task_id = service.start_diagnosis("speed")["taskId"]
            background(lambda: watch(task_id))
        except ContractError as error:
            show(error.code)

    for row in (
        (("询问", lambda: ask_model(False)), ("询问并允许检测", lambda: ask_model(True)), ("测速", measure)),
        (("家庭", lambda: select_scene("home")), ("校园", lambda: select_scene("campus")),
         ("校园认证", lambda: action("campus_auth", True)),
         ("启用守护", lambda: action("campus_guard", True)),
         ("停止守护", lambda: action("campus_guard", False))),
    ):
        bar = ttk.Frame(panel)
        bar.pack(fill="x")
        for label, command in row:
            ttk.Button(bar, text=label, command=command).pack(side="left")

    poll()
    try:
        root.mainloop()
    finally:
        if guard is not None:
            guard.stop()


if __name__ == "__main__":
    main()
