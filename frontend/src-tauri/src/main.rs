#![cfg_attr(all(windows, not(debug_assertions)), windows_subsystem = "windows")]

use hmac::{Hmac, Mac};
use rand::{rngs::OsRng, RngCore};
use serde_json::{json, Value};
use sha2::Sha256;
use std::{
    io::{BufRead, BufReader},
    process::{Child, Command, Stdio},
    sync::{Arc, RwLock, Mutex, atomic::{AtomicBool, Ordering}},
    time::{Duration, Instant},
};
use tauri::Manager;
use tauri_plugin_dialog::{DialogExt, MessageDialogButtons};

fn show_quick(app: &tauri::AppHandle) -> Result<(), String> {
    let quick = app.get_webview_window("quick").ok_or("快捷窗口不存在")?;
    let monitor = app.get_webview_window("main").and_then(|main| main.current_monitor().ok().flatten())
        .or_else(|| quick.primary_monitor().ok().flatten()).ok_or("无法读取屏幕")?;
    let area = monitor.work_area();
    let margin = (12.0 * monitor.scale_factor()).round() as u32;
    let outer = quick.outer_size().map_err(|e| e.to_string())?;
    let inner = quick.inner_size().map_err(|e| e.to_string())?;
    let width = (460.0 * monitor.scale_factor()).round() as u32;
    let height = (680.0 * monitor.scale_factor()).round() as u32;
    quick.set_size(tauri::PhysicalSize::new(
        width.min(area.size.width.saturating_sub(2*margin + outer.width.saturating_sub(inner.width))).max(1),
        height.min(area.size.height.saturating_sub(2*margin + outer.height.saturating_sub(inner.height))).max(1)
    )).map_err(|e| e.to_string())?;
    let size = quick.outer_size().map_err(|e| e.to_string())?;
    let x = area.position.x + area.size.width.saturating_sub(margin + size.width) as i32;
    let y = area.position.y + margin.min(area.size.height.saturating_sub(size.height)) as i32;
    quick.set_position(tauri::PhysicalPosition::new(x, y)).map_err(|e| e.to_string())?;
    let _=quick.unminimize();
    quick.show().map_err(|e| e.to_string())?;
    quick.set_focus().map_err(|e| e.to_string())
}

fn token() -> String {
    let mut bytes = [0; 32];
    OsRng.fill_bytes(&mut bytes);
    hex::encode(bytes)
}

struct Sidecar {
    child: Mutex<Child>,
    client: reqwest::blocking::Client,
    port: u16,
    bearer: String,
    confirmation: String,
}

impl Sidecar {
    fn start() -> Result<Self, Box<dyn std::error::Error>> {
        let mut command = if cfg!(debug_assertions) {
            let root = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("../..");
            let python = std::env::var_os("CNM_PYTHON").unwrap_or_else(|| "python3".into());
            let mut command = Command::new(python);
            command.args(["-m", "backend.service"]).current_dir(root);
            command
        } else {
            let mut executable = std::env::current_exe()?.with_file_name("network-sidecar");
            if cfg!(windows) {
                executable.set_extension("exe");
            }
            Command::new(executable)
        };
        #[cfg(windows)]
        {
            use std::os::windows::process::CommandExt;
            const CREATE_NO_WINDOW: u32 = 0x08000000;
            command.creation_flags(CREATE_NO_WINDOW);
        }
        command.stdin(Stdio::piped());
        Self::start_with(command)
    }

    fn start_with(mut command: Command) -> Result<Self, Box<dyn std::error::Error>> {
        let bearer = token();
        let confirmation = token();
        let client = reqwest::blocking::Client::builder()
            .no_proxy()
            .timeout(Duration::from_secs(115))
            .build()?;
        command.stdin(Stdio::piped());
        let mut child = command
            .env("CNM_DESKTOP_EXE", std::env::current_exe()?)
            .env("CNM_DESKTOP_PID", std::process::id().to_string())
            .env("CNM_DESKTOP_VERSION", env!("CARGO_PKG_VERSION"))
            .env("CNM_SESSION_TOKEN", &bearer)
            .env("CNM_CONFIRMATION_KEY", &confirmation)
            .stdout(Stdio::piped())
            .spawn()?;
        let stdout = child.stdout.take().expect("stdout pipe");
        let (send, receive) = std::sync::mpsc::channel();
        std::thread::spawn(move || {
            let mut line = String::new();
            let result = BufReader::new(stdout).read_line(&mut line).map(|_| line);
            let _ = send.send(result);
        });
        let port = match receive.recv_timeout(Duration::from_secs(45)) {
            Ok(Ok(line)) if line.is_empty() => Err("本机服务在就绪前关闭了输出"),
            Ok(Ok(line)) => serde_json::from_str::<Value>(&line)
                .ok()
                .and_then(|ready| ready["port"].as_u64())
                .and_then(|port| u16::try_from(port).ok())
                .filter(|port| *port != 0)
                .ok_or("本机服务返回了无效的就绪消息"),
            Ok(Err(_)) => Err("无法读取本机服务的就绪消息"),
            Err(_) => Err("等待本机服务就绪超时"),
        };
        match port {
            Ok(port) => Ok(Self {
                child: Mutex::new(child),
                client,
                port,
                bearer,
                confirmation,
            }),
            Err(error) => {
                stop_child(&mut child);
                Err(error.into())
            }
        }
    }

    fn request(
        &self,
        method: reqwest::Method,
        path: &str,
        body: Option<Value>,
    ) -> Result<Value, String> {
        let mut request = self
            .client
            .request(method, format!("http://127.0.0.1:{}{}", self.port, path))
            .bearer_auth(&self.bearer);
        if let Some(body) = body {
            request = request.json(&body);
        }
        let response = request.send().map_err(|_| "本机服务连接失败".to_string())?;
        let success = response.status().is_success();
        let result: Value = response
            .json()
            .map_err(|_| "本机服务响应无效".to_string())?;
        if success {
            Ok(result["data"].clone())
        } else {
            Err(result["code"]
                .as_str()
                .unwrap_or("本机服务请求失败")
                .to_owned())
        }
    }

    fn execute_confirmed(&self, id: &str) -> Result<Value, String> {
        let mut mac = Hmac::<Sha256>::new_from_slice(self.confirmation.as_bytes())
            .map_err(|_| "无法确认操作")?;
        mac.update(format!("cnm:campus-guard:{id}").as_bytes());
        self.request(
            reqwest::Method::POST,
            "/v1/actions/execute",
            Some(json!({
                "previewId": id, "confirmation": hex::encode(mac.finalize().into_bytes()),
                "idempotencyKey": token(),
            })),
        )
    }
}

fn stop_child(child: &mut Child) {
    // The frozen sidecar shuts down on stdin EOF, including if the desktop crashes.
    if child.stdin.take().is_some() {
        let deadline = Instant::now() + Duration::from_secs(3);
        while Instant::now() < deadline {
            match child.try_wait() {
                Ok(Some(_)) => return,
                Ok(None) => std::thread::sleep(Duration::from_millis(25)),
                Err(_) => break,
            }
        }
    }
    let _ = child.kill();
    let _ = child.wait();
}

impl Drop for Sidecar {
    fn drop(&mut self) {
        if let Ok(mut child) = self.child.lock() {
            stop_child(&mut child);
        }
    }
}

struct ManagedSidecar {
    current: RwLock<Option<Arc<Sidecar>>>,
    stopping: AtomicBool,
}

impl ManagedSidecar {
    fn new() -> Self { Self { current: RwLock::new(None), stopping: AtomicBool::new(false) } }
    fn get(&self) -> Result<Arc<Sidecar>, String> {
        if self.stopping.load(Ordering::Relaxed) { return Err("本机服务正在退出".into()); }
        if let Some(service) = self.current.read().map_err(|_| "服务状态不可读")?.as_ref() {
            if service.child.lock().map_err(|_| "进程状态不可读")?.try_wait().map_err(|_| "进程状态不可读")?.is_none() {
                return Ok(service.clone());
            }
        }
        let mut current = self.current.write().map_err(|_| "服务状态不可写")?;
        if let Some(service) = current.as_ref() {
            if service.child.lock().map_err(|_| "进程状态不可读")?.try_wait().map_err(|_| "进程状态不可读")?.is_none() {
                return Ok(service.clone());
            }
        }
        let service = Arc::new(Sidecar::start().map_err(|_| "无法启动本机服务，请检查安装包完整性后重试")?);
        *current = Some(service.clone());
        Ok(service)
    }
    fn restart(&self) -> Result<Arc<Sidecar>, String> {
        let mut current = self.current.write().map_err(|_| "服务状态不可写")?;
        if let Some(service) = current.take() {
            if let Ok(mut child) = service.child.lock() { stop_child(&mut child); }
        }
        drop(current);
        self.get()
    }
    fn shutdown(&self) {
        self.stopping.store(true, Ordering::Relaxed);
        if let Ok(current) = self.current.read() {
            if let Some(service) = current.as_ref() {
                if let Ok(mut child) = service.child.lock() { stop_child(&mut child); }
            }
        }
    }
}

#[tauri::command]
async fn network(
    app: tauri::AppHandle,
    window: tauri::WebviewWindow,
    operation: String,
    payload: Value,
) -> Result<Value, String> {
    tauri::async_runtime::spawn_blocking(move || {
        use reqwest::Method;
        if operation=="window_theme" {
            let theme=if payload["dark"].as_bool().unwrap_or(false){tauri::Theme::Dark}else{tauri::Theme::Light};
            for window in app.webview_windows().values(){let _=window.set_theme(Some(theme.clone()));}
            return Ok(json!({"applied":true}));
        }
        if operation=="show_quick" {
            show_quick(&app)?;
            return Ok(json!({"shown":true}));
        }
        if operation=="quit_app" { app.exit(0); return Ok(json!({"exiting":true})); }
        if operation=="hide_quick" {
            if let Some(quick)=app.get_webview_window("quick") { let _=quick.hide(); }
            return Ok(json!({"hidden":true}));
        }
        if operation=="open_main" {
            let page=payload["page"].as_str().unwrap_or("overview");
            if !["overview","diagnosis","speed","proxy","history","agent","settings"].contains(&page) {return Err("未知页面".into());}
            if let Some(main)=app.get_webview_window("main") {
                let _=main.unminimize();let _=main.show();let _=main.set_focus();
                let value=serde_json::to_string(page).map_err(|_| "无法打开页面")?;
                if payload["page"].is_string() { let _=main.eval(format!("window.dispatchEvent(new CustomEvent('network-navigate',{{detail:{value}}}));")); }
            }
            if let Some(quick)=app.get_webview_window("quick") { let _=quick.hide(); }
            return Ok(json!({"opened":true}));
        }
        if operation=="qa_windows" && std::env::var_os("CNM_BUNDLE_SMOKE").is_some() {
            let main=app.get_webview_window("main").ok_or("main missing")?;
            if payload["resize"].as_bool().unwrap_or(false) {
                main.set_size(tauri::LogicalSize::new(900.0,680.0)).map_err(|e|e.to_string())?;
                return Ok(json!({"resized":true}));
            }
            main.close().map_err(|e| e.to_string())?;
            std::thread::sleep(Duration::from_millis(400));
            let quick=app.get_webview_window("quick").ok_or("quick missing")?;
            let monitor=quick.current_monitor().map_err(|e| e.to_string())?.ok_or("monitor missing")?;
            let area=monitor.work_area();let pos=quick.outer_position().map_err(|e|e.to_string())?;
            let size=quick.outer_size().map_err(|e|e.to_string())?;
            let margin=(12.0*monitor.scale_factor()).round() as i32;
            return Ok(json!({"mainHidden":!main.is_visible().unwrap_or(true),"quickVisible":quick.is_visible().unwrap_or(false),
                "aligned":(pos.x+size.width as i32-(area.position.x+area.size.width as i32-margin)).abs()<=2 && (pos.y-area.position.y-margin).abs()<=2,
                "position":{"x":pos.x,"y":pos.y},"workArea":{"x":area.position.x,"y":area.position.y,"width":area.size.width,"height":area.size.height}}));
        }
        let manager = app.state::<ManagedSidecar>();
        if operation == "restart_backend" {
            if !app.dialog().message("重启本机服务会取消当前任务并停止代理与共享。校园守护仅按已保存的授权和网络绑定恢复。").parent(&window).buttons(MessageDialogButtons::OkCancel).blocking_show() { return Ok(Value::Null); }
            let service = manager.restart()?;
            return service.request(Method::GET, "/v1/status", None);
        }
        let service = manager.get()?;
        match operation.as_str() {
            "open_release" => {
                use tauri_plugin_opener::OpenerExt;
                app.opener().open_url("https://github.com/new-campus-network/campus-network-connection/releases", None::<&str>)
                    .map_err(|_| "无法打开系统浏览器")?;
                Ok(json!({"opened": true}))
            }
            "open_profile_url" => {
                use tauri_plugin_opener::OpenerExt;
                let profiles = service.request(Method::GET, "/v1/profiles", None)?;
                let id = payload["id"].as_str().ok_or("INVALID_INPUT")?;
                let field = payload["field"].as_str().filter(|value| matches!(*value, "official_url" | "selfservice_url")).ok_or("INVALID_INPUT")?;
                let profile = profiles["profiles"].as_array().ok_or("INVALID_INPUT")?.iter()
                    .find(|value| value["id"].as_str() == Some(id)).ok_or("NOT_FOUND")?;
                let url = profile[field].as_str().filter(|value| value.starts_with("https://") || value.starts_with("http://")).ok_or("INVALID_INPUT")?;
                app.opener().open_url(url, None::<&str>).map_err(|_| "无法打开系统浏览器")?;
                Ok(json!({"opened": true}))
            }
            "sharing_guides" => service.request(Method::GET, "/v1/sharing/guides", None),
            "campus_sessions" => service.request(Method::GET, "/v1/campus/sessions", None),
            "agent_progress" => service.request(Method::GET,"/v1/agent/progress",None),
            "retest_repair" => service.request(Method::POST,"/v1/repairs/retest",Some(payload)),
            "proxy" => service.request(Method::GET, "/v1/proxy", None),
            "activity" => service.request(Method::GET, "/v1/activity", None),
            "status" => service.request(Method::GET, "/v1/status", None),
            "capabilities" => service.request(Method::GET, "/v1/capabilities", None),
            "export_data_backup" => {
                let data=service.request(Method::GET,"/v1/data/backup",None)?;
                let source=data["path"].as_str().ok_or("备份路径无效")?;
                if let Some(file)=app.dialog().file().set_file_name("networkdesk-backup.sqlite3").blocking_save_file() {
                    let target=file.into_path().map_err(|_| "无法保存到所选位置")?;
                    std::fs::copy(source,target).map_err(|_| "备份保存失败")?;
                    Ok(json!({"saved":true}))
                } else { Ok(json!({"saved":false})) }
            }
            "restore_data_backup" => {
                if let Some(file)=app.dialog().file().add_filter("Network Desk database", &["sqlite3","db","backup"]).blocking_pick_file() {
                    let source=file.into_path().map_err(|_| "无法读取所选备份")?;
                    if !app.dialog().message("恢复本机数据备份并重启服务。当前数据会保留为恢复前副本；校园网络绑定须重新验证，云端发送会关闭。仅选择可信备份。").parent(&window).buttons(MessageDialogButtons::OkCancel).blocking_show() { return Ok(Value::Null); }
                    service.request(Method::POST,"/v1/data/restore",Some(json!({"path":source})))?;
                    manager.restart()?;
                    Ok(json!({"restored":true}))
                } else { Ok(Value::Null) }
            }
            "stage_update" => {
                let hash = payload["sha256"].as_str().ok_or("INVALID_INPUT")?;
                if let Some(file) = app.dialog().file().add_filter("Network Desk ZIP", &["zip"]).blocking_pick_file() {
                    let path = file.into_path().map_err(|_| "无法读取所选文件")?;
                    service.request(Method::POST, "/v1/update/stage", Some(json!({"path":path,"sha256":hash})))
                } else { Ok(Value::Null) }
            }
            "update_check" => service.request(Method::POST,"/v1/update/check",Some(json!({}))),
            "update_download" => service.request(Method::POST,"/v1/update/download",Some(json!({}))),
            "update_status" => service.request(Method::GET,"/v1/update/status",None),
            "test_model" => service.request(Method::POST, "/v1/model/test", Some(payload)),
            "model_key" => service.request(Method::POST, "/v1/model/key", Some(json!({}))),
            "settings" => service.request(Method::GET, "/v1/settings", None),
            "save_settings" => {
                let result = service.request(Method::PUT, "/v1/settings", Some(payload))?;
                Ok(result)
            }
            "profiles" => service.request(Method::GET, "/v1/profiles", None),
            "save_profile" => service.request(Method::POST, "/v1/profiles", Some(payload)),
            "select_profile" => service.request(Method::POST, "/v1/profiles/select", Some(payload)),
            "delete_profile" => service.request(Method::POST, "/v1/profiles/delete", Some(payload)),
            "export_profiles" => service.request(Method::GET, "/v1/profiles/export", None),
            "export_profiles_file" | "export_report_file" => {
                let (path, filename) = if operation == "export_profiles_file" {
                    ("/v1/profiles/export", "network-profiles.json")
                } else { ("/v1/history", "network-report.json") };
                let data = service.request(Method::GET, path, None)?;
                if let Some(file) = app.dialog().file().set_file_name(filename).blocking_save_file() {
                    let path = file.into_path().map_err(|_| "无法保存到所选位置")?;
                    let content = serde_json::to_vec_pretty(&data).map_err(|_| "无法生成导出文件")?;
                    std::fs::write(path, content).map_err(|_| "文件保存失败")?;
                    Ok(json!({"saved": true}))
                } else { Ok(json!({"saved": false})) }
            }
            "import_profiles" => service.request(Method::POST, "/v1/profiles/import", Some(payload)),
            "portal_candidates" => service.request(Method::GET, "/v1/portal/candidates", None),
            "history" => service.request(Method::GET, "/v1/history", None),
            "clear_history" => service.request(Method::POST, "/v1/history/clear", Some(json!({}))),
            "scene" => service.request(Method::PUT, "/v1/scene", Some(payload)),
            "task" if matches!(payload["kind"].as_str(), Some("diagnose" | "speed" | "portal_discovery" | "profile_validation" | "sharing_check")) => {
                service.request(Method::POST, "/v1/tasks", Some(payload))
            }
            "cancel_chat" => service.request(Method::POST,"/v1/chat/cancel",Some(json!({}))),
            "chat" => service.request(Method::POST, "/v1/chat", Some(payload)),
            "snapshot" | "cancel" => {
                let id = payload["taskId"]
                    .as_str()
                    .filter(|id| id.len() == 16 && id.bytes().all(|b| b.is_ascii_hexdigit()))
                    .ok_or("INVALID_INPUT")?;
                if operation == "cancel" {
                    service.request(Method::POST, &format!("/v1/tasks/{id}/cancel"), None)
                } else {
                    service.request(Method::GET, &format!("/v1/tasks/{id}"), None)
                }
            }
            "confirm" => {
                let updating = payload["action"].as_str() == Some("update_apply");
                let preview =
                    service.request(Method::POST, "/v1/actions/preview", Some(payload))?;
                let id = preview["previewId"].as_str().ok_or("预览无效")?;
                let impact = preview["impact"].as_str().ok_or("预览无效")?;
                if !app
                    .dialog()
                    .message(impact)
                    .title("确认网络操作")
                    .parent(&window)
                    .buttons(MessageDialogButtons::OkCancel)
                    .blocking_show()
                {
                    return Ok(Value::Null);
                }
                let result = service.execute_confirmed(id)?;
                if updating { app.exit(0); }
                Ok(result)
            }
            _ => Err("INVALID_INPUT".into()),
        }
    })
    .await
    .map_err(|_| "本机操作中断".to_string())?
}

struct BundleSmoke(Option<std::path::PathBuf>);

#[tauri::command]
fn bundle_smoke_result(app: tauri::AppHandle, passed: bool, details: Option<Value>) -> Result<(), String> {
    let smoke = app.state::<BundleSmoke>();
    let path = smoke.0.as_ref().ok_or("Bundle smoke test is disabled")?;
    let service = app.state::<ManagedSidecar>().get()?;
    std::fs::write(
        path,
        format!("BUNDLE_SMOKE passed={passed} port={}", service.port),
    )
    .map_err(|error| error.to_string())?;
    if let (Some(details),Ok(report))=(details,std::env::var("CNM_V4_QA_REPORT").or_else(|_|std::env::var("CNM_V3_QA_REPORT"))) { let _=std::fs::write(report,serde_json::to_string_pretty(&details).unwrap_or_default()); }
    app.exit(if passed { 0 } else { 1 });
    Ok(())
}

#[tauri::command]
fn update_health_result(passed: bool) -> Result<(), String> {
    if !passed { return Err("Health check failed".into()); }
    let path = std::env::var_os("CNM_UPDATE_HEALTH").ok_or("No update health request")?;
    let nonce = std::env::var("CNM_UPDATE_NONCE").map_err(|_| "No update nonce")?;
    std::fs::write(path, nonce).map_err(|_| "Cannot write update health".into())
}

fn main() {
    let report = std::env::var_os("CNM_BUNDLE_SMOKE").map(std::path::PathBuf::from);
    let smoke = report.is_some();
    tauri::Builder::default()
        .plugin(tauri_plugin_single_instance::init(|app, _, _| {
            if let Some(window) = app.get_webview_window("main") {
                let _ = window.show();
                let _ = window.set_focus();
            }
        }))
        .manage(BundleSmoke(report))
        .on_page_load(move |webview, payload| {
            if std::env::var_os("CNM_UPDATE_HEALTH").is_some() && webview.label()=="main" && payload.event() == tauri::webview::PageLoadEvent::Finished {
                let _ = webview.eval(r#"window.__TAURI_INTERNALS__.invoke('network',{operation:'status',payload:{}})
                    .then(value=>window.__TAURI_INTERNALS__.invoke('update_health_result',{passed:Number.isInteger(value.sceneRevision)}));"#);
            }
            if smoke && webview.label()=="main" && payload.event() == tauri::webview::PageLoadEvent::Finished {
                if std::env::var_os("CNM_V4_QA_REPORT").is_some() {
                    let _=webview.eval(include_str!("../../v4-qa.js"));
                    return;
                }
                if std::env::var_os("CNM_V3_QA_REPORT").is_some() {
                    let _=webview.eval(include_str!("../../v3-qa.js"));
                    return;
                }
                webview
                    .eval(
                        &r#"window.__TAURI_INTERNALS__.invoke('network', {operation: 'status', payload: {}})
                        .then(async status => {
                          if (!Number.isInteger(status.sceneRevision)) return false;
                          const chat = await window.__TAURI_INTERNALS__.invoke('network', {
                            operation: 'chat', payload: {prompt: '当前网络状态',
                              sceneRevision: status.sceneRevision, diagnosisRequested: false}
                          });
                          return chat.source === '__SMOKE_SOURCE__' && typeof chat.text === 'string';
                        })
                        .catch(() => false)
                        .then(passed => window.__TAURI_INTERNALS__.invoke('bundle_smoke_result', {passed}));"#.replace("__SMOKE_SOURCE__", if std::env::var_os("CNM_SMOKE_REQUIRE_CLOUD").is_some() {"deepseek"} else {"local"}),
                    )
                    .expect("inject bundle smoke");
            }
        })
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_notification::init())
        .plugin(tauri_plugin_opener::init())
        .setup(|app| {
            let managed = ManagedSidecar::new();
            let _ = managed.get();
            app.manage(managed);
            let handle = app.handle().clone();
            std::thread::spawn(move || loop {
                std::thread::sleep(Duration::from_secs(10));
                let Some(managed) = handle.try_state::<ManagedSidecar>() else { break; };
                let Ok(service) = managed.get() else { continue; };
                if let Ok(value) = service.request(reqwest::Method::GET, "/v1/notifications", None) {
                    use tauri_plugin_notification::NotificationExt;
                    if let Some(items) = value["notifications"].as_array() {
                        for item in items {
                            let _ = handle.notification().builder()
                                .title(item["title"].as_str().unwrap_or("个人网络助手"))
                                .body(item["body"].as_str().unwrap_or("网络状态变化"))
                                .show();
                        }
                    }
                }
            });
            use tauri::menu::{Menu, MenuItem};
            let show = MenuItem::with_id(app, "show", "打开个人网络助手", true, None::<&str>)?;
            let quit = MenuItem::with_id(app, "quit", "退出并停止后台服务", true, None::<&str>)?;
            let menu = Menu::with_items(app, &[&show, &quit])?;
            let mut tray = tauri::tray::TrayIconBuilder::with_id("networkdesk")
                .tooltip("个人网络助手").menu(&menu).show_menu_on_left_click(false)
                .on_tray_icon_event(|tray,event| {
                    if let tauri::tray::TrayIconEvent::Click { button:tauri::tray::MouseButton::Left, button_state:tauri::tray::MouseButtonState::Up, .. }=event {
                        if let Some(quick)=tray.app_handle().get_webview_window("quick") {
                            if quick.is_visible().unwrap_or(false) {let _=quick.hide();}
                            else {
                                let _=show_quick(tray.app_handle());
                            }
                        }
                    }
                })
                .on_menu_event(|app, event| match event.id.as_ref() {
                    "show" => {
                        if let Some(window) = app.get_webview_window("main") {
                            let _ = window.show();
                            let _ = window.set_focus();
                        }
                    }
                    "quit" => app.exit(0),
                    _ => (),
                });
            if let Some(icon) = app.default_window_icon() { tray = tray.icon(icon.clone()); }
            tray.build(app)?;
            Ok(())
        })
        .on_window_event(|window, event| {
            if window.label()=="quick" {
                if let tauri::WindowEvent::CloseRequested {api,..}=event {api.prevent_close();let _=window.hide();}

                return;
            }
            if let tauri::WindowEvent::CloseRequested { api, .. } = event {
                api.prevent_close();
                let _ = window.hide();
                let _ = show_quick(window.app_handle());
            }
        })
        .invoke_handler(tauri::generate_handler![network, bundle_smoke_result, update_health_result])
        .build(tauri::generate_context!())
        .expect("desktop startup")
        .run(|app, event| {
            if matches!(event, tauri::RunEvent::Exit) {
                if let Some(service) = app.try_state::<ManagedSidecar>() { service.shutdown(); }
            }
        });
}

#[cfg(test)]
mod tests {
    use super::*;
    use reqwest::Method;

    #[test]
    #[ignore = "requires the backend Python environment"]
    fn dead_sidecar_restarts_with_fresh_revision() {
        let directory = std::env::temp_dir().join(format!("networkdesk-restart-{}", token()));
        std::fs::create_dir_all(&directory).unwrap();
        std::env::set_var("CNM_TEST_DATA_DIR", &directory);
        let managed = ManagedSidecar::new();
        let first = managed.get().unwrap();
        let before = first.request(Method::GET, "/v1/status", None).unwrap();
        let old_pid = {
            let mut child = first.child.lock().unwrap();
            let pid = child.id(); child.kill().unwrap(); child.wait().unwrap(); pid
        };
        let second = managed.get().unwrap();
        assert_ne!(old_pid, second.child.lock().unwrap().id());
        let after = second.request(Method::GET, "/v1/status", None).unwrap();
        assert!(after["sceneRevision"].as_u64().unwrap() > before["sceneRevision"].as_u64().unwrap());
        managed.shutdown();
        std::env::remove_var("CNM_TEST_DATA_DIR");
        std::fs::remove_dir_all(directory).unwrap();
    }

    #[test]
    #[ignore = "requires the backend Python environment"]
    fn signed_confirmation_reaches_python_service() {
        let root = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("../..");
        let python = std::env::var_os("CNM_PYTHON").expect("set CNM_PYTHON");
        let mut command = Command::new(python);
        command.current_dir(root).args([
            "-c",
            r#"
from backend import service
from backend.campus import CampusGuard
from unittest.mock import patch
guard = CampusGuard({"auth_url":"https://campus.example","gateway":"192.0.2.1",
                     "username":"fixture","password":"fixture"})
original_init = service.NetworkService.__init__
def fixture_init(self, *args, **kwargs):
    original_init(self, *args, **kwargs)
    self.guard = guard
    self.store.set_many({"legacy_migrated": True})
MemoryStore = service.Store
with patch.object(service,"Store",side_effect=lambda *args: MemoryStore()), \
     patch.object(service.NetworkService,"__init__",fixture_init), \
     patch("core.netinfo.get_gateway", return_value="192.0.2.1"), \
     patch("core.auth.auth_reachable", return_value=True), \
     patch("core.auth.check_auth", side_effect=[False, True]), \
     patch("core.auth.try_login", return_value=True), \
     patch("core.auth.check_internet", return_value=True):
    service.main(watch_parent=True)
"#,
        ]);
        let service = Sidecar::start_with(command).expect("fixture service ready");
        let current = service.request(Method::GET, "/v1/status", None).unwrap();
        let campus = service
            .request(
                Method::PUT,
                "/v1/scene",
                Some(json!({
                    "scene":"campus", "expectedRevision": current["sceneRevision"]
                })),
            )
            .unwrap();
        let preview = service
            .request(
                Method::POST,
                "/v1/actions/preview",
                Some(json!({
                    "action":"campus_auth", "target":"local", "params":{"enabled":true},
                    "sceneRevision": campus["sceneRevision"]
                })),
            )
            .unwrap();
        let preview_id = preview["previewId"].as_str().unwrap();
        assert_eq!(
            service
                .request(
                    Method::POST,
                    "/v1/actions/execute",
                    Some(json!({
                        "previewId":preview_id,"confirmation":"invalid","idempotencyKey":"denied"
                    }))
                )
                .unwrap_err(),
            "CONFIRMATION_REQUIRED"
        );
        let task = service.execute_confirmed(preview_id).unwrap();
        let path = format!("/v1/tasks/{}", task["taskId"].as_str().unwrap());
        for _ in 0..50 {
            let snapshot = service.request(Method::GET, &path, None).unwrap();
            if snapshot["state"] == "succeeded" {
                assert_eq!(snapshot["evidence"][0]["result"], "normal");
                return;
            }
            std::thread::sleep(Duration::from_millis(50));
        }
        panic!("retest did not complete");
    }
}
