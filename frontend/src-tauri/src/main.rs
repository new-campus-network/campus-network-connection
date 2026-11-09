#![cfg_attr(all(windows, not(debug_assertions)), windows_subsystem = "windows")]

use hmac::{Hmac, Mac};
use rand::{rngs::OsRng, RngCore};
use serde_json::{json, Value};
use sha2::Sha256;
use std::{
    io::{BufRead, BufReader},
    process::{Child, Command, Stdio},
    sync::Mutex,
    time::{Duration, Instant},
};
use tauri::{Manager, State};
use tauri_plugin_dialog::{DialogExt, MessageDialogButtons};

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
        let mut child = command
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
    if child.stdin.take().is_some() && !cfg!(debug_assertions) {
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

#[tauri::command]
async fn network(
    app: tauri::AppHandle,
    window: tauri::WebviewWindow,
    operation: String,
    payload: Value,
) -> Result<Value, String> {
    tauri::async_runtime::spawn_blocking(move || {
        use reqwest::Method;
        let service: State<Sidecar> = app.state();
        match operation.as_str() {
            "status" => service.request(Method::GET, "/v1/status", None),
            "capabilities" => service.request(Method::GET, "/v1/capabilities", None),
            "scene" => service.request(Method::PUT, "/v1/scene", Some(payload)),
            "task" if matches!(payload["kind"].as_str(), Some("diagnose" | "speed")) => {
                service.request(Method::POST, "/v1/tasks", Some(payload))
            }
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
                service.execute_confirmed(id)
            }
            _ => Err("INVALID_INPUT".into()),
        }
    })
    .await
    .map_err(|_| "本机操作中断".to_string())?
}

struct BundleSmoke(Option<std::path::PathBuf>);

#[tauri::command]
fn bundle_smoke_result(app: tauri::AppHandle, passed: bool) -> Result<(), String> {
    let smoke = app.state::<BundleSmoke>();
    let path = smoke.0.as_ref().ok_or("Bundle smoke test is disabled")?;
    let service = app.state::<Sidecar>();
    std::fs::write(
        path,
        format!("BUNDLE_SMOKE passed={passed} port={}", service.port),
    )
    .map_err(|error| error.to_string())?;
    app.exit(if passed { 0 } else { 1 });
    Ok(())
}

fn main() {
    let report = std::env::var_os("CNM_BUNDLE_SMOKE").map(std::path::PathBuf::from);
    let smoke = report.is_some();
    tauri::Builder::default()
        .manage(BundleSmoke(report))
        .on_page_load(move |webview, payload| {
            if smoke && payload.event() == tauri::webview::PageLoadEvent::Finished {
                webview
                    .eval(
                        r#"window.__TAURI_INTERNALS__.invoke('network', {operation: 'status', payload: {}})
                        .then(status => status.scene === 'home' && Number.isInteger(status.sceneRevision))
                        .catch(() => false)
                        .then(passed => window.__TAURI_INTERNALS__.invoke('bundle_smoke_result', {passed}));"#,
                    )
                    .expect("inject bundle smoke");
            }
        })
        .plugin(tauri_plugin_dialog::init())
        .setup(|app| {
            app.manage(Sidecar::start()?);
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![network, bundle_smoke_result])
        .build(tauri::generate_context!())
        .expect("desktop startup")
        .run(|app, event| {
            if matches!(event, tauri::RunEvent::Exit) {
                if let Some(service) = app.try_state::<Sidecar>() {
                    if let Ok(mut child) = service.child.lock() {
                        stop_child(&mut child);
                    }
                }
            }
        });
}

#[cfg(test)]
mod tests {
    use super::*;
    use reqwest::Method;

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
with patch.object(service,"load_guard",return_value=guard), \
     patch("core.netinfo.get_gateway", return_value="192.0.2.1"), \
     patch("core.auth.auth_reachable", return_value=True), \
     patch("core.auth.check_auth", side_effect=[False, True]), \
     patch("core.auth.try_login", return_value=True), \
     patch("core.auth.check_internet", return_value=True):
    service.main()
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
