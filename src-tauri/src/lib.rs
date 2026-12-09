use regex::RegexBuilder;
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::{
    collections::{BTreeMap, HashMap},
    fs::{self, File, OpenOptions},
    io::{Read, Write},
    path::PathBuf,
    process::{Child, Command, Stdio},
    sync::{
        atomic::{AtomicU64, Ordering},
        Arc, Mutex,
    },
    time::Instant,
};
use tauri::{Emitter, Manager, RunEvent};
use tauri_plugin_shell::{
    process::{CommandChild, CommandEvent},
    ShellExt,
};
use tokio::sync::oneshot;
use uuid::Uuid;

#[cfg(target_os = "macos")]
use objc2::rc::Retained;
#[cfg(target_os = "macos")]
use objc2::runtime::{AnyObject, NSObject};
#[cfg(target_os = "macos")]
use objc2::{define_class, msg_send, sel, DefinedClass, MainThreadMarker, MainThreadOnly};
#[cfg(target_os = "macos")]
use objc2_app_kit::{
    NSAccessibility, NSButton, NSCellImagePosition, NSImage, NSLayoutAttribute,
    NSTitlebarAccessoryViewController, NSView, NSViewController, NSWindow, NSWindowTitleVisibility,
};
#[cfg(target_os = "macos")]
use objc2_foundation::NSString;
#[cfg(target_os = "macos")]
use std::cell::{Cell, RefCell};

mod storage;

const MODEL_PERMISSIVE_LICENSES: &[&str] = &[
    "apache-2.0",
    "mit",
    "bsd-2-clause",
    "bsd-3-clause",
    "isc",
    "mpl-2.0",
    "cc0-1.0",
    "unlicense",
    "zlib",
];

fn fetch_model_catalog() -> Value {
    let tasks = [
        ("Text generation", "text-generation"),
        ("Text to video", "text-to-video"),
        ("Text to image", "text-to-image"),
        ("Image to image / upscaling", "image-to-image"),
        ("Text to speech", "text-to-speech"),
        ("Speech recognition", "automatic-speech-recognition"),
        ("Image-text-to-text", "image-text-to-text"),
        ("Text generation", "text-generation"),
        ("Image-text-to-text", "image-text-to-text"),
    ];
    let mut source_urls = Vec::new();
    let mut errors = Vec::new();
    let mut candidates = BTreeMap::<String, Value>::new();
    for (index, (task_name, task_tag)) in tasks.iter().enumerate() {
        let mut url = model_catalog_query(index, tasks.len(), task_tag);
        for field in [
            "pipeline_tag",
            "downloads",
            "lastModified",
            "cardData",
            "tags",
            "gated",
            "evalResults",
            "siblings",
        ] {
            url.push_str(&format!("&expand%5B%5D={field}"));
        }
        source_urls.push(url.clone());
        let mut command = Command::new("curl");
        command.args([
            "--silent",
            "--show-error",
            "--fail",
            "--location",
            "--connect-timeout",
            "4",
            "--max-time",
            "10",
            "--max-filesize",
            "4000000",
            "--user-agent",
            "Tara-Model-Discovery/1.0",
            &url,
        ]);
        let payload = command
            .output()
            .ok()
            .filter(|output| output.status.success())
            .and_then(|output| serde_json::from_slice::<Value>(&output.stdout).ok());
        let Some(rows) = payload.and_then(|value| value.as_array().cloned()) else {
            errors.push(json!({"task": if index == 6 {"text-generation GGUF"} else {task_tag}, "error": "The public model catalog could not be checked."}));
            continue;
        };
        for info in rows {
            let Some(mut candidate) = model_candidate(&info, task_name, task_tag) else {
                continue;
            };
            if matches!(*task_tag, "text-generation" | "image-text-to-text")
                && candidate["gguf_variants"].as_array().is_some_and(|rows| !rows.is_empty())
            {
                enrich_model_gguf_metadata(&mut candidate, task_name, task_tag);
            }
            let key = format!("{}:{}", candidate["id"].as_str().unwrap_or(""), task_tag);
            candidates.entry(key).or_insert(candidate);
        }
    }
    let mut values = candidates.into_values().collect::<Vec<_>>();
    values.sort_by(|left, right| {
        left["task"]
            .as_str()
            .cmp(&right["task"].as_str())
            .then_with(|| right["downloads"].as_u64().cmp(&left["downloads"].as_u64()))
            .then_with(|| left["id"].as_str().cmp(&right["id"].as_str()))
    });
    json!({
        "source": "Hugging Face Hub public model API",
        "source_urls": source_urls,
        "candidates": values,
        "errors": errors,
        "notice": "License tags, popularity, and recency are catalog metadata, not proof of quality or Tara compatibility. Verify each model card and license before use."
    })
}

fn model_catalog_query(index: usize, task_count: usize, task_tag: &str) -> String {
    if index == task_count.saturating_sub(1) {
        // GGUF conversion repositories often omit pipeline_tag, so a task
        // filter silently hides the exact repository we need to inspect.
        "https://huggingface.co/api/models?sort=downloads&direction=-1&limit=30&search=SmolVLM".to_owned()
    } else {
        let mut url = format!("https://huggingface.co/api/models?pipeline_tag={task_tag}&sort=downloads&direction=-1&limit=12");
        if index == task_count.saturating_sub(2) {
            url.push_str("&search=GGUF");
        }
        url
    }
}

fn enrich_model_gguf_metadata(candidate: &mut Value, task_name: &str, task_tag: &str) {
    let Some(repo) = candidate["id"].as_str() else { return; };
    let url = format!("https://huggingface.co/api/models/{repo}?blobs=true");
    let payload = Command::new("curl")
        .args(["--silent", "--show-error", "--fail", "--location", "--connect-timeout", "3", "--max-time", "6", "--max-filesize", "4000000", "--user-agent", "Tara-Model-Discovery/1.0", &url])
        .output()
        .ok()
        .filter(|output| output.status.success())
        .and_then(|output| serde_json::from_slice::<Value>(&output.stdout).ok());
    if let Some(detail) = payload.and_then(|info| model_candidate(&info, task_name, task_tag)) {
        if detail["id"] == candidate["id"] && detail["license"] == candidate["license"] {
            *candidate = detail;
        }
    }
}

fn model_candidate(info: &Value, task_name: &str, task_tag: &str) -> Option<Value> {
    let id = info
        .get("modelId")
        .and_then(Value::as_str)
        .or_else(|| info.get("id").and_then(Value::as_str))?;
    let parts = id.split('/').collect::<Vec<_>>();
    if parts.len() != 2
        || parts.iter().any(|part| {
            part.is_empty() || part.contains("..") || part.chars().any(char::is_control)
        })
    {
        return None;
    }
    let license = info
        .get("cardData")
        .and_then(|v| v.get("license"))
        .and_then(Value::as_str)
        .map(str::to_lowercase)
        .filter(|v| !v.trim().is_empty())
        .or_else(|| {
            info.get("tags").and_then(Value::as_array).and_then(|tags| {
                tags.iter()
                    .filter_map(Value::as_str)
                    .find_map(|tag| tag.strip_prefix("license:").map(str::to_lowercase))
            })
        })?;
    if !MODEL_PERMISSIVE_LICENSES.contains(&license.as_str()) {
        return None;
    }
    let gated = info
        .get("gated")
        .is_some_and(|v| !v.is_null() && *v != Value::Bool(false) && *v != "false");
    if gated {
        return None;
    }
    let quant_pattern = regex::Regex::new(
        r"(?i)(?:^|[-_.])(Q[2-8](?:_K(?:_[SML])?|_[0-9])|IQ[1-4]_[A-Z]{1,3})(?:[-_.]|$)",
    )
    .ok()?;
    let mut files_by_quant = BTreeMap::<String, Vec<Value>>::new();
    let mut vision_projectors = Vec::new();
    for sibling in info
        .get("siblings")
        .and_then(Value::as_array)
        .into_iter()
        .flatten()
    {
        let filename = sibling
            .as_str()
            .or_else(|| sibling.get("rfilename").and_then(Value::as_str))?;
        if filename.to_ascii_lowercase().contains("mmproj")
            && filename.to_ascii_lowercase().ends_with(".gguf")
            && !filename.split('/').any(|part| part == "..")
        {
            let size = sibling
                .get("size")
                .and_then(Value::as_u64)
                .or_else(|| {
                    sibling
                        .get("lfs")
                        .and_then(|v| v.get("size"))
                        .and_then(Value::as_u64)
                })
                .unwrap_or(0);
            let oid = sibling
                .get("lfs")
                .and_then(|v| v.get("oid"))
                .and_then(Value::as_str)
                .unwrap_or("");
            let sha256 = oid
                .strip_prefix("sha256:")
                .filter(|hex| hex.len() == 64 && hex.chars().all(|c| c.is_ascii_hexdigit()))
                .or_else(|| sibling.get("lfs").and_then(|v| v.get("sha256")).and_then(Value::as_str).filter(|hex| hex.len() == 64 && hex.chars().all(|c| c.is_ascii_hexdigit())));
            vision_projectors.push(json!({"filename":filename,"size_bytes":size,"sha256":sha256}));
            continue;
        }
        if !filename.to_ascii_lowercase().ends_with(".gguf")
            || filename.split('/').any(|part| part == "..")
        {
            continue;
        }
        let leaf = filename.rsplit('/').next().unwrap_or(filename);
        let Some(capture) = quant_pattern
            .captures(leaf)
            .and_then(|capture| capture.get(1))
        else {
            continue;
        };
        let quant = capture.as_str().to_ascii_uppercase().replace('-', "_");
        let size = sibling
            .get("size")
            .and_then(Value::as_u64)
            .or_else(|| {
                sibling
                    .get("lfs")
                    .and_then(|v| v.get("size"))
                    .and_then(Value::as_u64)
            })
            .unwrap_or(0);
        let lfs_oid = sibling
            .get("lfs")
            .and_then(|v| v.get("oid"))
            .and_then(Value::as_str)
            .unwrap_or("");
        let checksum = lfs_oid
            .strip_prefix("sha256:")
            .filter(|hex| hex.len() == 64 && hex.chars().all(|c| c.is_ascii_hexdigit()))
            .or_else(|| sibling.get("lfs").and_then(|v| v.get("sha256")).and_then(Value::as_str).filter(|hex| hex.len() == 64 && hex.chars().all(|c| c.is_ascii_hexdigit())));
        files_by_quant
            .entry(quant)
            .or_default()
            .push(json!({"filename":filename,"size_bytes":size,"sha256":checksum}));
    }
    let mut variants = files_by_quant.into_iter().map(|(quant, files)| {
        let total = files.iter().filter_map(|file| file["size_bytes"].as_u64()).sum::<u64>();
        let names = files.iter().filter_map(|file| file["filename"].as_str()).collect::<Vec<_>>();
        json!({"quant":quant,"filename":names.first().copied().unwrap_or(""),"files":files,"size_bytes":total})
    }).collect::<Vec<_>>();
    variants.sort_by(|left, right| {
        let rank = |value: &Value| match value["quant"].as_str().unwrap_or("") {
            "Q4_K_M" => 0,
            "Q4_K_S" => 1,
            "Q4_0" => 2,
            _ => 3,
        };
        rank(left)
            .cmp(&rank(right))
            .then_with(|| left["quant"].as_str().cmp(&right["quant"].as_str()))
    });
    let evaluations = info
        .get("evalResults")
        .and_then(Value::as_array)
        .cloned()
        .unwrap_or_default()
        .into_iter()
        .filter_map(|row| {
            let mut output = serde_json::Map::new();
            for key in [
                "task_type",
                "dataset",
                "dataset_type",
                "metric_type",
                "metric_name",
                "metric_value",
            ] {
                if let Some(value) = row
                    .get(key)
                    .filter(|value| value.is_string() || value.is_number())
                {
                    output.insert(key.into(), value.clone());
                }
            }
            (!output.is_empty()).then_some(Value::Object(output))
        })
        .collect::<Vec<_>>();
    let downloads = info.get("downloads").and_then(Value::as_u64).unwrap_or(0);
    let storage = info.get("usedStorage").and_then(Value::as_u64).unwrap_or(0);
    let encoded_id = id.replace(' ', "%20");
    Some(json!({
        "id":id,"task":task_name,"pipeline_tag":task_tag,"license":license,"downloads":downloads,
        "last_modified":info.get("lastModified").and_then(Value::as_str).unwrap_or(""),
        "estimated_storage_bytes":storage,"gguf_variants":variants,"vision_projectors":vision_projectors,"evaluations":evaluations,
        "url":format!("https://huggingface.co/{encoded_id}"),
        "compatibility":"Needs local runtime, hardware, and quality validation."
    }))
}

#[cfg(target_os = "macos")]
struct SidebarTitlebarIvars {
    window: tauri::WebviewWindow,
    collapsed: Cell<bool>,
}

#[cfg(target_os = "macos")]
define_class!(
    #[unsafe(super(NSObject))]
    #[thread_kind = MainThreadOnly]
    #[ivars = SidebarTitlebarIvars]
    struct SidebarTitlebarTarget;

    impl SidebarTitlebarTarget {
        #[unsafe(method(toggleSidebar:))]
        fn toggle_sidebar(&self, _sender: &NSButton) {
            let collapsed = !self.ivars().collapsed.get();
            self.ivars().collapsed.set(collapsed);
            let script = sidebar_toggle_script(collapsed);
            let _ = self.ivars().window.eval(&script);
        }
    }
);

#[cfg(target_os = "macos")]
thread_local! {
    // NSControl keeps its target weakly. Retain it on the AppKit main thread for
    // the lifetime of the window so the title bar button remains actionable.
    static SIDEBAR_TITLEBAR_TARGETS: RefCell<Vec<Retained<SidebarTitlebarTarget>>> = const { RefCell::new(Vec::new()) };
}

#[cfg(target_os = "macos")]
fn sidebar_toggle_script(collapsed: bool) -> String {
    format!(
        "(() => {{ const frame = document.querySelector('iframe[data-tara-legacy]'); const target = frame?.contentDocument || document; target.dispatchEvent(new CustomEvent('tara:toggle-sidebar', {{ detail: {{ collapsed: {collapsed} }} }})); }})()"
    )
}

#[cfg(target_os = "macos")]
fn install_sidebar_titlebar_accessory(window: &tauri::WebviewWindow) -> Result<(), String> {
    let mtm = MainThreadMarker::new().ok_or("title bar setup must run on the main thread")?;
    let raw_window = window
        .ns_window()
        .map_err(|_| "native window is unavailable")?;
    let native_window = unsafe { &*raw_window.cast::<NSWindow>() };

    let allocated = SidebarTitlebarTarget::alloc(mtm).set_ivars(SidebarTitlebarIvars {
        window: window.clone(),
        collapsed: Cell::new(false),
    });
    let target: Retained<SidebarTitlebarTarget> = unsafe { msg_send![super(allocated), init] };
    let title = NSString::from_str("Tara");
    let tooltip = NSString::from_str("Toggle Sidebar");
    let symbol_name = NSString::from_str("sidebar.left");
    let image =
        NSImage::imageWithSystemSymbolName_accessibilityDescription(&symbol_name, Some(&tooltip));
    let button = if let Some(image) = image {
        unsafe {
            NSButton::buttonWithTitle_image_target_action(
                &title,
                &image,
                Some(target.as_ref() as &AnyObject),
                Some(sel!(toggleSidebar:)),
                mtm,
            )
        }
    } else {
        unsafe {
            NSButton::buttonWithTitle_target_action(
                &title,
                Some(target.as_ref() as &AnyObject),
                Some(sel!(toggleSidebar:)),
                mtm,
            )
        }
    };
    button.setBordered(false);
    button.setImagePosition(NSCellImagePosition::ImageRight);
    button.setToolTip(Some(&tooltip));
    button.setAccessibilityLabel(Some(&tooltip));

    let accessory = NSTitlebarAccessoryViewController::new(mtm);
    let accessory_view: &NSView = button.as_ref();
    let accessory_controller: &NSViewController = accessory.as_ref();
    accessory_controller.setView(accessory_view);
    accessory.setLayoutAttribute(NSLayoutAttribute::Left);
    native_window.setTitleVisibility(NSWindowTitleVisibility::Hidden);
    native_window.addTitlebarAccessoryViewController(&accessory);
    SIDEBAR_TITLEBAR_TARGETS.with(|targets| targets.borrow_mut().push(target));
    Ok(())
}

const PROTOCOL_VERSION: u64 = 1;
const MAX_FRAME_BYTES: usize = 1_048_576;
const WORKER_NAME: &str = "tara-python";
const MAX_UPLOAD_BYTES: u64 = 540_000_000;
const MAX_UPLOAD_CHUNK: usize = 256_000;
const MAX_RESPONSE_CHUNK: usize = 256_000;

#[derive(Debug, Serialize, Deserialize)]
struct WorkerFrame {
    version: u64,
    #[serde(default)]
    request_id: String,
    #[serde(rename = "type", default)]
    kind: String,
    #[serde(default)]
    operation: String,
    #[serde(default)]
    worker: String,
    #[serde(default)]
    worker_version: String,
    #[serde(default)]
    operations: Vec<String>,
    #[serde(default)]
    payload: Value,
    #[serde(default)]
    code: String,
    #[serde(default)]
    message: String,
    #[serde(default)]
    retryable: bool,
    #[serde(default)]
    sequence: u64,
    #[serde(default)]
    stage: String,
    #[serde(default)]
    percent: Option<u8>,
}

#[derive(Clone, Serialize)]
struct WorkerProgress {
    request_id: String,
    sequence: u64,
    stage: String,
    percent: Option<u8>,
    message: String,
}

#[derive(Clone, Serialize)]
struct WorkerStatus {
    status: &'static str,
    worker_version: String,
}

struct Inner {
    child: Mutex<Option<CommandChild>>,
    pending: Mutex<HashMap<String, oneshot::Sender<Result<WorkerFrame, String>>>>,
    ready: Mutex<Option<String>>,
    alive: Mutex<bool>,
    generation: AtomicU64,
    uploads: Mutex<HashMap<String, UploadEntry>>,
    responses: Mutex<std::collections::HashSet<String>>,
    authorizations: Mutex<HashMap<String, PendingAuthorization>>,
    gguf_jobs: Mutex<HashMap<String, GgufJob>>,
    gguf_children: Mutex<HashMap<String, Arc<Mutex<Child>>>>,
}

#[derive(Clone)]
struct GgufJob {
    state: Value,
    plan: Value,
}

struct PendingAuthorization {
    operation: String,
    payload: Value,
    created: Instant,
    reply: Option<oneshot::Sender<bool>>,
    generation: u64,
}

async fn request_user_authorization(
    app: &tauri::AppHandle,
    inner: &Arc<Inner>,
    operation: &str,
    target: &str,
    question: &str,
) -> Result<bool, String> {
    if target.len() > 512 || question.trim().is_empty() || question.len() > 6000 {
        return Err("invalid_request".into());
    }
    let generation = inner.generation.load(Ordering::SeqCst);
    let request_id = Uuid::new_v4().simple().to_string();
    let (sender, receiver) = oneshot::channel();
    {
        let mut pending = inner.authorizations.lock().map_err(|_| "unavailable")?;
        pending.retain(|_, item| item.created.elapsed() < std::time::Duration::from_secs(300));
        if pending.len() >= 64 {
            return Err("too_many_requests".into());
        }
        pending.insert(
            request_id.clone(),
            PendingAuthorization {
                operation: operation.to_owned(),
                payload: Value::Null,
                created: Instant::now(),
                reply: Some(sender),
                generation: inner.generation.load(Ordering::SeqCst),
            },
        );
    }
    if app
        .emit(
            "permission-request",
            json!({
                "request_id": request_id,
                "operation": operation,
                "target": target,
                "question": question
            }),
        )
        .is_err()
    {
        inner
            .authorizations
            .lock()
            .ok()
            .map(|mut pending| pending.remove(&request_id));
        return Ok(false);
    }
    let approval_timeout = if operation == "api.request" {
        std::time::Duration::from_secs(60)
    } else {
        std::time::Duration::from_secs(300)
    };
    match tokio::time::timeout(approval_timeout, receiver).await {
        Ok(Ok(allowed)) => Ok(allowed
            && inner.generation.load(Ordering::SeqCst) == generation
            && *inner.alive.lock().map_err(|_| "unavailable")?),
        _ => {
            inner
                .authorizations
                .lock()
                .ok()
                .map(|mut pending| pending.remove(&request_id));
            Ok(false)
        }
    }
}

struct UploadEntry {
    file: File,
    path: PathBuf,
    total: u64,
    written: u64,
    method: String,
    target: String,
    headers: HashMap<String, String>,
}

#[derive(Clone)]
struct WorkerManager(Arc<Inner>);

fn write_worker_frame(inner: &Inner, frame: Value) -> Result<(), String> {
    let mut bytes = serde_json::to_vec(&frame).map_err(|_| "invalid_request")?;
    bytes.push(b'\n');
    if bytes.len() > MAX_FRAME_BYTES {
        return Err("resource_limit".into());
    }
    Ok(inner
        .child
        .lock()
        .map_err(|_| "worker unavailable")?
        .as_mut()
        .ok_or("worker unavailable")?
        .write(&bytes)
        .map_err(|_| "worker_crashed")?)
}

fn validate_write_target(payload: &Value) -> Result<(PathBuf, bool), String> {
    let raw_path = payload
        .get("path")
        .and_then(Value::as_str)
        .ok_or("invalid_request")?;
    let content = payload
        .get("content")
        .and_then(Value::as_str)
        .ok_or("invalid_request")?;
    if content.len() > 300_000 {
        return Err("resource_limit".into());
    }
    let requested = PathBuf::from(raw_path);
    if !requested.is_absolute() || requested.file_name().is_none() {
        return Err("invalid_request".into());
    }
    let parent = requested
        .parent()
        .ok_or("invalid_request")?
        .canonicalize()
        .map_err(|_| "invalid_target")?;
    let leaf = requested.file_name().ok_or("invalid_request")?;
    let original_target = parent.join(leaf);
    let exists = original_target.exists();
    let target = if exists {
        let meta = fs::symlink_metadata(&original_target).map_err(|_| "invalid_target")?;
        if !meta.file_type().is_file() && !meta.file_type().is_symlink() {
            return Err("invalid_target".into());
        }
        original_target
            .canonicalize()
            .map_err(|_| "invalid_target")?
    } else {
        original_target
    };
    if is_protected_path(&target)
        || configured_access_for(&target)?.as_deref() != Some("read-write")
    {
        return Err("access_denied".into());
    }
    Ok((target, exists))
}

fn configured_access_for(target: &PathBuf) -> Result<Option<String>, String> {
    let config = std::env::var_os("TARA_CONFIG")
        .map(PathBuf::from)
        .unwrap_or_else(|| {
            dirs::home_dir()
                .unwrap_or_default()
                .join(".tara/config.json")
        });
    let data: Value =
        serde_json::from_slice(&fs::read(config).map_err(|_| "settings_unavailable")?)
            .map_err(|_| "settings_unavailable")?;
    let folders = data
        .get("folders")
        .and_then(Value::as_array)
        .ok_or("folder_access_unavailable")?;
    let mut best: Option<(usize, String)> = None;
    for folder in folders {
        let Some(access) = folder.get("access").and_then(Value::as_str) else {
            continue;
        };
        if !matches!(access, "read-only" | "read-write") {
            continue;
        }
        let Some(raw_root) = folder.get("path").and_then(Value::as_str) else {
            continue;
        };
        let Ok(root) = PathBuf::from(raw_root).canonicalize() else {
            continue;
        };
        if target.starts_with(&root) {
            let depth = root.components().count();
            if best
                .as_ref()
                .is_none_or(|(current_depth, _)| depth > *current_depth)
            {
                best = Some((depth, access.to_owned()));
            }
        }
    }
    Ok(best.map(|(_, access)| access))
}

fn is_protected_path(target: &PathBuf) -> bool {
    let Some(home) = dirs::home_dir() else {
        return true;
    };
    [
        home.join(".ssh"),
        home.join("Library/Keychains"),
        home.join("Library/Cookies"),
        home.join(".tara"),
    ]
    .iter()
    .any(|blocked| target.starts_with(blocked))
}

fn validate_read_target(raw_path: &str, expect_directory: bool) -> Result<PathBuf, String> {
    let requested = PathBuf::from(raw_path);
    if !requested.is_absolute() {
        return Err("invalid_request".into());
    }
    let target = requested.canonicalize().map_err(|_| "invalid_target")?;
    let metadata = fs::metadata(&target).map_err(|_| "invalid_target")?;
    if (expect_directory && !metadata.is_dir()) || (!expect_directory && !metadata.is_file()) {
        return Err("invalid_target".into());
    }
    if is_protected_path(&target) || configured_access_for(&target)?.is_none() {
        return Err("access_denied".into());
    }
    Ok(target)
}

fn read_file_payload(payload: &Value) -> Result<Value, String> {
    let raw = payload
        .get("path")
        .and_then(Value::as_str)
        .ok_or("invalid_request")?;
    let path = validate_read_target(raw, false)?;
    let bytes = fs::read(path).map_err(|_| "read_failed")?;
    let text = String::from_utf8_lossy(&bytes);
    let text: String = text.chars().take(80_000).collect();
    Ok(json!({"ok": true, "text": text}))
}

fn list_directory_payload(payload: &Value) -> Result<Value, String> {
    let raw = payload
        .get("path")
        .and_then(Value::as_str)
        .ok_or("invalid_request")?;
    let path = validate_read_target(raw, true)?;
    let mut entries = fs::read_dir(path)
        .map_err(|_| "read_failed")?
        .take(1000)
        .filter_map(Result::ok)
        .filter_map(|entry| {
            let name = entry.file_name().to_string_lossy().into_owned();
            if matches!(name.as_str(), ".git" | "node_modules") {
                return None;
            }
            let kind = entry.file_type().ok()?;
            if !kind.is_dir() && !kind.is_file() {
                return None;
            }
            Some((name, kind.is_dir()))
        })
        .collect::<Vec<_>>();
    entries.sort_by(|left, right| left.0.to_lowercase().cmp(&right.0.to_lowercase()));
    let names = entries
        .into_iter()
        .take(200)
        .map(
            |(name, is_dir)| {
                if is_dir {
                    format!("{name}/")
                } else {
                    name
                }
            },
        )
        .collect::<Vec<_>>();
    Ok(json!({"ok": true, "entries": names}))
}

fn search_directory_payload(payload: &Value) -> Result<Value, String> {
    let raw = payload
        .get("path")
        .and_then(Value::as_str)
        .ok_or("invalid_request")?;
    let query = payload
        .get("query")
        .and_then(Value::as_str)
        .ok_or("invalid_request")?;
    if query.is_empty() || query.len() > 256 {
        return Err("invalid_request".into());
    }
    let regex = RegexBuilder::new(query)
        .size_limit(1_000_000)
        .build()
        .map_err(|_| "invalid_query")?;
    let root = validate_read_target(raw, true)?;
    let mut directories = vec![root.clone()];
    let mut output = Vec::new();
    let mut visited_files = 0usize;
    let mut visited_bytes = 0u64;
    while let Some(directory) = directories.pop() {
        let Ok(entries) = fs::read_dir(directory) else {
            continue;
        };
        for entry in entries.filter_map(Result::ok) {
            let name = entry.file_name().to_string_lossy().into_owned();
            if name.starts_with('.') || name == "node_modules" {
                continue;
            }
            let Ok(kind) = entry.file_type() else {
                continue;
            };
            if kind.is_dir() {
                directories.push(entry.path());
                continue;
            }
            if !kind.is_file() {
                continue;
            }
            visited_files += 1;
            if visited_files > 500 {
                break;
            }
            let Ok(metadata) = entry.metadata() else {
                continue;
            };
            if metadata.len() > 2_000_000
                || visited_bytes.saturating_add(metadata.len()) > 20_000_000
            {
                continue;
            }
            let Ok(bytes) = fs::read(entry.path()) else {
                continue;
            };
            visited_bytes = visited_bytes.saturating_add(bytes.len() as u64);
            if bytes.contains(&0) {
                continue;
            }
            let contents = String::from_utf8_lossy(&bytes);
            for (line_number, line) in contents.lines().enumerate() {
                if regex.is_match(line) {
                    let entry_path = entry.path();
                    let relative = entry_path
                        .strip_prefix(&root)
                        .unwrap_or(&entry_path)
                        .to_string_lossy();
                    output.push(format!("{}:{}:{}", relative, line_number + 1, line.trim()));
                    if output.len() >= 40 {
                        break;
                    }
                }
            }
            if output.len() >= 40 {
                break;
            }
        }
        if visited_files > 500 || output.len() >= 40 {
            break;
        }
    }
    let mut text = output.join("\n");
    if text.is_empty() {
        text = "No matches.".into();
    }
    if text.len() > 12_000 {
        let mut end = 12_000;
        while !text.is_char_boundary(end) {
            end -= 1;
        }
        text.truncate(end);
    }
    Ok(json!({"ok": true, "text": text}))
}

fn api_permission_intent(
    method: &str,
    path: &str,
    body: &str,
) -> Result<Option<(String, String)>, String> {
    let route = path.split('?').next().unwrap_or(path);
    if method == "GET" {
        if !route.starts_with("/api/charts/download/") {
            let one_segment_id = |prefix: &str| {
                route.strip_prefix(prefix).is_some_and(|id| {
                    !id.is_empty()
                        && id.len() <= 80
                        && id.chars().all(|c| c.is_ascii_alphanumeric() || c == '-')
                })
            };
            let valid_hex_id =
                |id: &str| id.len() == 32 && id.chars().all(|c| c.is_ascii_hexdigit());
            let media_content = route
                .strip_prefix("/api/media/")
                .and_then(|rest| rest.strip_suffix("/content"))
                .is_some_and(valid_hex_id);
            let artifact_content = route
                .strip_prefix("/api/artifacts/")
                .is_some_and(valid_hex_id);
            let known_read = matches!(
                route,
                "/api/health"
                    | "/api/media"
                    | "/api/video/characters/bin"
                    | "/api/preferences"
                    | "/api/settings"
                    | "/api/settings/model-discovery"
                    | "/api/models/setup"
                    | "/api/history"
                    | "/api/conversations"
                    | "/api/memory"
                    | "/api/video/projects"
                    | "/api/video/characters"
            ) || media_content
                || artifact_content
                || one_segment_id("/api/models/install/")
                || one_segment_id("/api/video/jobs/")
                || one_segment_id("/api/jobs/");
            if known_read {
                return Ok(None);
            }
            return Err(
                "This API read route is not available until its Rust broker is implemented.".into(),
            );
        }
    }
    if matches!(
        route,
        "/api/skills/download"
            | "/api/open-location"
            | "/api/settings/mcp"
            | "/api/video/settings"
            | "/api/voice/model"
            | "/api/confirm"
            | "/api/stop"
    ) {
        return Err("This action is not available until its Rust broker is implemented.".into());
    }
    if route == "/api/preferences" && method == "POST" {
        let data: Value = serde_json::from_str(body).map_err(|_| "invalid_request")?;
        let values = data
            .as_object()
            .filter(|values| !values.is_empty())
            .ok_or("invalid_request")?;
        for (key, value) in values {
            let text = value.as_str().ok_or("invalid_request")?;
            let allowed = match key.as_str() {
                "response_mode" => matches!(text, "casual" | "formal"),
                "speech_output_mode" => matches!(text, "always" | "voice_only"),
                "theme" => matches!(text, "light" | "dark" | "system"),
                "speech_recognition_language" => {
                    !text.is_empty()
                        && text.len() <= 16
                        && text.chars().all(|c| c.is_ascii_alphanumeric() || c == '-')
                }
                _ => false,
            };
            if !allowed {
                return Err("invalid_request".into());
            }
        }
    }
    if route == "/api/settings/context" && method == "POST" {
        let data: Value = serde_json::from_str(body).map_err(|_| "invalid_request")?;
        let values = data
            .as_object()
            .filter(|values| !values.is_empty())
            .ok_or("invalid_request")?;
        for (key, value) in values {
            let allowed = match key.as_str() {
                "context_window" => value
                    .as_u64()
                    .is_some_and(|number| (1..=2_000_000).contains(&number)),
                "conversation_history_limit" => value
                    .as_str()
                    .is_some_and(|range| matches!(range, "all" | "6" | "12" | "24")),
                _ => false,
            };
            if !allowed {
                return Err("invalid_request".into());
            }
        }
    }
    if matches!(
        route,
        "/api/settings/approval" | "/api/settings/output-directories"
    ) {
        return Err(
            "This settings change is not available until the Rust settings broker is implemented."
                .into(),
        );
    }
    let protected_mutation = matches!(
        route,
        "/api/models/install"
            | "/api/models/uninstall"
            | "/api/settings/mcp"
            | "/api/settings/mcp/remove"
            | "/api/settings/skill"
            | "/api/video/generate"
            | "/api/video/segments/update"
            | "/api/video/license"
            | "/api/models/license/ltx25"
            | "/api/settings/model-discovery"
            | "/api/voice/admin/primary"
            | "/api/voice/admin/transfer"
            | "/api/voice/enrollments/export"
            | "/api/voice/profiles/export"
            | "/api/voice/preview"
            | "/api/voice/profiles/name"
            | "/api/voice/profiles/rename"
            | "/api/voice/enrollment/start"
            | "/api/voice/enrollment/sample"
            | "/api/voice/profiles/preview"
            | "/api/settings/voice-mode"
            | "/api/settings/model-capabilities"
            | "/api/memory"
            | "/api/memory/edit"
            | "/api/conversations/rename"
    ) || route.ends_with("/delete")
        || route.ends_with("/trash")
        || route.ends_with("/restore")
        || route.starts_with("/api/media/") && route.ends_with("/rename")
        || route.ends_with("/merge")
        || route.ends_with("/remove")
        || route.ends_with("/uninstall")
        || route.ends_with("/resume")
        || route.starts_with("/api/artifacts/download/")
        || method == "GET" && route.starts_with("/api/charts/download/")
        || method == "DELETE";
    if !protected_mutation {
        // Keep the Python compatibility API behind an explicit route inventory.
        // A typo or newly-added endpoint must not silently gain mutation access.
        let known_mutation = matches!(
            route,
            "/api/turn"
                | "/api/media/upload"
                | "/api/charts/stage"
                | "/api/conversations"
                | "/api/conversations/rename"
                | "/api/video/projects"
                | "/api/video/projects/update"
                | "/api/video/prompt"
                | "/api/video/story-plan"
                | "/api/video/segments/prompt"
                | "/api/video/characters"
                | "/api/video/settings"
                | "/api/video/subtitles"
                | "/api/video/segments/update"
                | "/api/preferences"
                | "/api/settings/context"
                | "/api/settings/model-capabilities"
                | "/api/settings/voice-mode"
                | "/api/voice/model"
                | "/api/voice/select"
                | "/api/voice/preview"
                | "/api/voice/enrollment/start"
                | "/api/voice/enrollment/sample"
                | "/api/voice/enrollment/cancel"
                | "/api/voice/profiles/name"
                | "/api/voice/profiles/rename"
                | "/api/voice/profiles/preview"
                | "/api/voice/enrollments/export"
                | "/api/voice/profiles/export"
                | "/api/voice/language"
                | "/api/memory"
                | "/api/memory/edit"
                | "/api/voice"
                | "/api/transcribe"
                | "/api/interrupt"
                | "/api/turn/cancel"
                | "/api/interrupt-voice"
                | "/api/confirm"
                | "/api/stop"
        ) || route.starts_with("/api/media/")
            && ["/rename", "/trash", "/restore"]
                .iter()
                .any(|suffix| route.ends_with(suffix))
            || route.starts_with("/api/video/jobs/") && route.ends_with("/cancel")
            || route.starts_with("/api/models/install/")
                && (route.ends_with("/cancel") || route.ends_with("/resume"));
        if known_mutation {
            return Ok(None);
        }
        return Err(
            "This API mutation is not available until its Rust broker is implemented.".into(),
        );
    }
    let data: Value = if body.is_empty() {
        Value::Null
    } else {
        serde_json::from_str(body).map_err(|_| "invalid_request")?
    };
    if route == "/api/models/install"
        && data.get("model_id").and_then(Value::as_str) == Some("hf_gguf")
    {
        let repo = data
            .get("repo")
            .and_then(Value::as_str)
            .ok_or("invalid_request")?;
        let quant = data
            .get("quant")
            .and_then(Value::as_str)
            .ok_or("invalid_request")?;
        let parts = repo.split('/').collect::<Vec<_>>();
        let valid_repo = parts.len() == 2
            && parts.iter().all(|part| {
                !part.is_empty()
                    && part.len() <= 96
                    && part
                        .chars()
                        .all(|c| c.is_ascii_alphanumeric() || matches!(c, '-' | '_' | '.'))
                    && !part.starts_with('.')
                    && !part.ends_with('.')
            });
        let valid_quant =
            regex::Regex::new(r"^(?:Q[2-8](?:_K(?:_[SML])?|_[0-9])|IQ[1-4]_[A-Z]{1,3})$")
                .expect("static quantization expression")
                .is_match(quant);
        if !valid_repo
            || !valid_quant
            || data.get("accepted_terms").and_then(Value::as_bool) != Some(true)
        {
            return Err("invalid_request".into());
        }
    }
    let target = if method == "GET" && route.starts_with("/api/charts/download/") {
        let token = route.trim_start_matches("/api/charts/download/");
        if token.len() != 32 || !token.chars().all(|c| c.is_ascii_hexdigit()) {
            return Err("invalid_request".into());
        }
        let kind = path
            .split_once('?')
            .map(|(_, query)| {
                query
                    .split('&')
                    .find_map(|item| item.strip_prefix("kind="))
                    .unwrap_or("chart")
            })
            .unwrap_or("chart");
        if !matches!(kind, "chart" | "image") {
            return Err("invalid_request".into());
        }
        format!("{kind} artifact {token}")
    } else if method == "DELETE" && route.starts_with("/api/conversations/") {
        let id = route.trim_start_matches("/api/conversations/");
        if id.is_empty()
            || id.len() > 80
            || !id.chars().all(|c| c.is_ascii_alphanumeric() || c == '-')
        {
            return Err("invalid_request".into());
        }
        let title = data
            .get("title")
            .and_then(Value::as_str)
            .unwrap_or("saved conversation");
        if title.trim().is_empty() || title.len() > 160 || title.chars().any(char::is_control) {
            return Err("invalid_request".into());
        }
        format!(
            "conversation “{}” ({})",
            title.trim(),
            &id[id.len().saturating_sub(8)..]
        )
    } else if route == "/api/models/install" || route == "/api/models/uninstall" {
        let model = data
            .get("repo")
            .and_then(Value::as_str)
            .or_else(|| data.get("model_id").and_then(Value::as_str))
            .or_else(|| data.get("id").and_then(Value::as_str))
            .unwrap_or("");
        let quant = data.get("quant").and_then(Value::as_str).unwrap_or("");
        if quant.is_empty() {
            model.to_owned()
        } else {
            if data.get("model_id").and_then(Value::as_str) == Some("hf_gguf") {
                format!("Hugging Face GGUF {model} ({quant})")
            } else {
                format!("{model} ({quant})")
            }
        }
    } else if route == "/api/settings/mcp" {
        data.get("url")
            .and_then(Value::as_str)
            .unwrap_or("")
            .to_owned()
    } else if method == "DELETE" && route.starts_with("/api/video/projects/") {
        let project_id = route.trim_start_matches("/api/video/projects/");
        if project_id.is_empty()
            || project_id.len() > 80
            || !project_id
                .chars()
                .all(|c| c.is_ascii_alphanumeric() || c == '-')
            || !data
                .get("delete_media_files")
                .and_then(Value::as_bool)
                .is_some()
        {
            return Err("invalid_request".into());
        }
        format!("video project {project_id}")
    } else if route == "/api/video/segments/update" {
        let project_id = data
            .get("project_id")
            .and_then(Value::as_str)
            .ok_or("invalid_request")?;
        let export_index = data
            .get("export_index")
            .and_then(Value::as_u64)
            .ok_or("invalid_request")?;
        let start = data
            .get("start")
            .and_then(Value::as_f64)
            .filter(|value| value.is_finite() && *value >= 0.0)
            .ok_or("invalid_request")?;
        let end = data
            .get("end")
            .and_then(Value::as_f64)
            .filter(|value| value.is_finite() && *value > start)
            .ok_or("invalid_request")?;
        if project_id.is_empty()
            || project_id.len() > 80
            || !project_id
                .chars()
                .all(|c| c.is_ascii_alphanumeric() || c == '-')
            || end - start > 5.0
        {
            return Err("invalid_request".into());
        }
        format!("project {project_id}, export {export_index}, section {start:.2}–{end:.2}s")
    } else if route == "/api/settings/model-discovery" {
        let action = match data.get("action").and_then(Value::as_str).unwrap_or("") {
            "check_now" => "check for model updates now".to_owned(),
            "pause" => "pause scheduled model discovery".to_owned(),
            "resume" => "resume scheduled model discovery".to_owned(),
            "skip" => "skip this model discovery cycle".to_owned(),
            "set_interval" => format!(
                "set model discovery interval to {} days",
                data.get("interval_days")
                    .and_then(Value::as_u64)
                    .unwrap_or(0)
            ),
            _ => return Err("invalid_request".into()),
        };
        action
    } else if route == "/api/settings/voice-mode" {
        let mode = data.get("mode").and_then(Value::as_str).unwrap_or("");
        if !matches!(mode, "profiles" | "open") {
            return Err("invalid_request".into());
        }
        format!("voice input mode: {mode}")
    } else if route == "/api/settings/skill" {
        let id = data
            .get("id")
            .and_then(Value::as_str)
            .ok_or("invalid_request")?;
        let enabled = data
            .get("enabled")
            .and_then(Value::as_bool)
            .ok_or("invalid_request")?;
        if id.is_empty()
            || id.len() > 100
            || !id
                .chars()
                .all(|c| c.is_ascii_alphanumeric() || matches!(c, '_' | '-'))
        {
            return Err("invalid_request".into());
        }
        format!("{} skill {id}", if enabled { "enable" } else { "disable" })
    } else if route == "/api/settings/model-capabilities" {
        if data.get("restore_defaults").and_then(Value::as_bool) == Some(true) {
            "restore installed model capability defaults".to_owned()
        } else {
            let valid_capabilities = [
                "text_generation",
                "video_generation",
                "video_text_encoder",
                "video_upscaling",
                "video_section_update",
                "video_quality_review",
                "narration",
                "ambient_audio",
            ];
            let mut changes = Vec::new();
            if let Some(assignments) = data.get("assignments").and_then(Value::as_object) {
                for (capability, model) in assignments {
                    let model = model.as_str().ok_or("invalid_request")?;
                    if !valid_capabilities.contains(&capability.as_str())
                        || model.is_empty()
                        || model.len() > 160
                        || model.chars().any(char::is_control)
                    {
                        return Err("invalid_request".into());
                    }
                    changes.push(format!("{capability} → {model}"));
                }
            }
            if let Some(value) = data.get("review_approval_percent") {
                let value = value
                    .as_u64()
                    .filter(|value| *value <= 100)
                    .ok_or("invalid_request")?;
                changes.push(format!("video review threshold: {value}%"));
            }
            if let Some(value) = data.get("review_max_iterations") {
                let value = value
                    .as_u64()
                    .filter(|value| (1..=10).contains(value))
                    .ok_or("invalid_request")?;
                changes.push(format!("maximum video retakes: {value}"));
            }
            if changes.is_empty() {
                return Err("invalid_request".into());
            }
            changes.join(" · ")
        }
    } else if route == "/api/memory" || route == "/api/memory/edit" {
        let fact = data
            .get("fact")
            .and_then(Value::as_str)
            .ok_or("invalid_request")?;
        let fact = fact.trim();
        if fact.is_empty() || fact.len() > 8_000 {
            return Err("invalid_request".into());
        }
        format!("saved fact: {}", fact.chars().take(240).collect::<String>())
    } else if route == "/api/voice/enrollment/sample" || route == "/api/voice/profiles/preview" {
        let query = path.split_once('?').map(|(_, query)| query).unwrap_or("");
        let mut profile_id = None;
        let mut language = None;
        for item in query.split('&') {
            let Some((key, value)) = item.split_once('=') else {
                continue;
            };
            let valid = !value.is_empty()
                && value.len() <= 64
                && value
                    .chars()
                    .all(|c| c.is_ascii_alphanumeric() || matches!(c, '-' | '_'));
            if key == "profile_id" {
                if !valid {
                    return Err("invalid_request".into());
                }
                profile_id = Some(value);
            } else if key == "language" {
                if !valid {
                    return Err("invalid_request".into());
                }
                language = Some(value);
            }
        }
        let profile_id = profile_id.ok_or("invalid_request")?;
        let language = language.ok_or("invalid_request")?;
        format!("Speaker profile {profile_id}, language {language}")
    } else {
        [
            "conversation_id",
            "id",
            "project_id",
            "character_id",
            "profile_id",
            "speaker_id",
            "source_id",
            "target_id",
            "id",
            "language",
            "name",
            "filename",
            "voice",
            "title",
        ]
        .iter()
        .filter_map(|key| {
            data.get(key)
                .and_then(Value::as_str)
                .map(|value| format!("{key}: {}", value.chars().take(120).collect::<String>()))
        })
        .collect::<Vec<_>>()
        .join(" · ")
    };
    let target = if target.is_empty() {
        route.to_owned()
    } else {
        target.chars().take(300).collect()
    };
    if target.chars().any(char::is_control) {
        return Err("invalid_request".into());
    }
    let action = if route == "/api/models/install"
        && data.get("model_id").and_then(Value::as_str) == Some("hf_gguf")
    {
        "download this reviewed GGUF model and select it for Tara"
    } else if route == "/api/models/install" {
        "install the selected model"
    } else if route == "/api/models/uninstall" {
        "remove the selected model"
    } else if route.ends_with("/resume") {
        "resume the selected model download"
    } else if route == "/api/settings/mcp" {
        "contact this remote MCP endpoint and save it"
    } else if route == "/api/settings/mcp/remove" {
        "remove this MCP endpoint"
    } else if route == "/api/settings/model-discovery" {
        "change the model discovery schedule"
    } else if route == "/api/settings/voice-mode" {
        "change whether voice input requires a speaker profile match"
    } else if route == "/api/settings/skill" {
        "change this skill's availability"
    } else if route == "/api/settings/model-capabilities" {
        "change Tara's model capability or video review settings"
    } else if route == "/api/memory" {
        "save this fact in Tara's local memory"
    } else if route == "/api/memory/edit" {
        "replace this saved fact in Tara's local memory"
    } else if route == "/api/conversations/rename" {
        "rename this saved conversation"
    } else if route == "/api/voice/admin/primary" {
        "make the selected speaker profile the primary voice identity"
    } else if route == "/api/voice/admin/transfer" {
        "transfer voice administration to the selected profile"
    } else if route == "/api/voice/enrollments/export" {
        "export the selected speaker enrollment"
    } else if route == "/api/voice/profiles/export" {
        "export the selected speaker profile"
    } else if route == "/api/voice/preview" {
        "play a preview of the selected local voice"
    } else if route == "/api/voice/profiles/name" {
        "save a name for the new speaker profile"
    } else if route == "/api/voice/profiles/rename" {
        "rename the selected speaker profile"
    } else if route == "/api/voice/enrollment/start" {
        "start speaker enrollment for the selected profile and language"
    } else if route == "/api/voice/enrollment/sample" {
        "add this recorded sample to speaker enrollment"
    } else if route == "/api/voice/profiles/preview" {
        "check the selected speaker profile using this temporary recording"
    } else if route == "/api/settings/skill" {
        "change this skill setting"
    } else if route == "/api/video/generate" {
        "start local video generation for this project"
    } else if route == "/api/video/segments/update" {
        "regenerate this selected video section using the local video model"
    } else if route == "/api/video/license" || route == "/api/models/license/ltx25" {
        "record acceptance of the selected model terms"
    } else if method == "GET" && route.starts_with("/api/charts/download/") {
        "save this chart to Tara's configured output folder"
    } else if route.starts_with("/api/artifacts/download/") {
        "save this generated file to Tara’s configured output folder"
    } else if method == "DELETE" && route.starts_with("/api/video/projects/") {
        if data.get("delete_media_files").and_then(Value::as_bool) == Some(true) {
            "permanently delete this video project and its generated media files"
        } else {
            "permanently delete this video project while leaving generated media files in place"
        }
    } else if method == "DELETE" && route.starts_with("/api/conversations/") {
        "permanently delete this saved conversation; generated files not downloaded will also be removed"
    } else if method == "DELETE" {
        "permanently delete this selected item"
    } else if route.ends_with("/delete") || route.ends_with("/trash") {
        "delete or move this item to trash"
    } else if route.ends_with("/restore") {
        "restore this item"
    } else if route.starts_with("/api/media/") && route.ends_with("/rename") {
        "rename this media item"
    } else if route.ends_with("/merge") {
        "merge these saved items"
    } else if route.ends_with("/uninstall") {
        "remove this installed item"
    } else {
        "change this local item"
    };
    Ok(Some((
        target.clone(),
        format!("Allow Tara to {action}?\n{target}"),
    )))
}

fn set_clipboard_text(text: &str) -> Result<(), String> {
    #[cfg(target_os = "macos")]
    let mut child = Command::new("/usr/bin/pbcopy")
        .stdin(Stdio::piped())
        .spawn()
        .map_err(|_| "unavailable")?;
    #[cfg(target_os = "windows")]
    let mut child = Command::new("clip.exe")
        .stdin(Stdio::piped())
        .spawn()
        .map_err(|_| "unavailable")?;
    #[cfg(all(unix, not(target_os = "macos")))]
    let mut child = Command::new("xclip")
        .args(["-selection", "clipboard"])
        .stdin(Stdio::piped())
        .spawn()
        .map_err(|_| "unavailable")?;
    child
        .stdin
        .take()
        .ok_or("unavailable")?
        .write_all(text.as_bytes())
        .map_err(|_| "unavailable")?;
    if !child.wait().map_err(|_| "unavailable")?.success() {
        return Err("unavailable".into());
    }
    Ok(())
}

fn write_text_atomically(target: &PathBuf, content: &str) -> Result<(), String> {
    let parent = target.parent().ok_or("invalid_target")?;
    let temp = parent.join(format!(".tara-write-{}.tmp", Uuid::new_v4().simple()));
    #[cfg(unix)]
    let existing_permissions = fs::metadata(target).ok().map(|meta| {
        use std::os::unix::fs::PermissionsExt;
        fs::Permissions::from_mode(meta.permissions().mode() & 0o777)
    });
    #[cfg(not(unix))]
    let existing_permissions = fs::metadata(target).ok().map(|meta| meta.permissions());
    let mut options = OpenOptions::new();
    options.write(true).create_new(true);
    #[cfg(unix)]
    {
        use std::os::unix::fs::OpenOptionsExt;
        options.mode(0o600);
    }
    let mut file = options.open(&temp).map_err(|_| "write_failed")?;
    let result = (|| {
        file.write_all(content.as_bytes())
            .map_err(|_| "write_failed")?;
        file.sync_all().map_err(|_| "write_failed")?;
        if let Some(permissions) = existing_permissions {
            fs::set_permissions(&temp, permissions).map_err(|_| "write_failed")?;
        }
        fs::rename(&temp, target).map_err(|_| "write_failed")?;
        Ok(())
    })();
    if result.is_err() {
        let _ = fs::remove_file(&temp);
    }
    result
}

#[tauri::command]
async fn permission_decide(
    worker: tauri::State<'_, WorkerManager>,
    request_id: String,
    decision: String,
) -> Result<(), String> {
    if Uuid::parse_str(&request_id).is_err() || !matches!(decision.as_str(), "once" | "cancel") {
        return Err("invalid_request".into());
    }
    let mut pending = worker
        .0
        .authorizations
        .lock()
        .map_err(|_| "unavailable")?
        .remove(&request_id)
        .ok_or("expired")?;
    if let Some(reply) = pending.reply.take() {
        let _ = reply.send(
            decision == "once" && pending.created.elapsed() <= std::time::Duration::from_secs(300),
        );
        return Ok(());
    }
    if pending.generation != worker.0.generation.load(Ordering::SeqCst)
        || !*worker.0.alive.lock().map_err(|_| "unavailable")?
    {
        return Err("worker_crashed".into());
    }
    let mut payload = json!({"ok": false, "message": "Cancelled. No action was taken."});
    if decision == "once" && pending.created.elapsed() <= std::time::Duration::from_secs(300) {
        match pending.operation.as_str() {
            "process.open_application" => {
                let app_name = pending
                    .payload
                    .get("app_name")
                    .and_then(Value::as_str)
                    .unwrap_or("");
                if app_name.trim().is_empty()
                    || app_name.len() > 120
                    || app_name.chars().any(char::is_control)
                    || app_name.contains('/')
                    || app_name.contains('\\')
                {
                    payload = json!({"ok": false, "message": "The app launch request is invalid."});
                } else {
                    match tokio::process::Command::new("/usr/bin/open")
                        .arg("-a")
                        .arg(app_name)
                        .status()
                        .await
                    {
                        Ok(status) if status.success() => {
                            payload = json!({"ok": true, "message": format!("Opened {app_name}.")})
                        }
                        Ok(_) => {
                            payload = json!({"ok": false, "message": format!("Could not open {app_name}.")})
                        }
                        Err(_) => {
                            payload = json!({"ok": false, "message": "Tara could not start the approved app launch."})
                        }
                    }
                }
            }
            "filesystem.write_text" => {
                match (
                    validate_write_target(&pending.payload),
                    pending.payload.get("content").and_then(Value::as_str),
                ) {
                    (Ok((target, _)), Some(content)) => {
                        match write_text_atomically(&target, content) {
                            Ok(()) => {
                                payload = json!({"ok": true, "message": format!("Wrote {}.", target.display())})
                            }
                            Err(_) => {
                                payload = json!({"ok": false, "message": "The file could not be written."})
                            }
                        }
                    }
                    _ => {
                        payload = json!({"ok": false, "message": "File access changed while approval was pending. No file was written."})
                    }
                }
            }
            "conversation.delete"
            | "conversation.merge"
            | "conversation.rename"
            | "authorization.confirm_once" => {
                payload = json!({"ok": true, "message": "Approved once for this exact conversation operation."});
            }
            _ => {
                payload = json!({"ok": false, "message": "This permission request is no longer supported."})
            }
        }
    }
    write_worker_frame(
        &worker.0,
        json!({
            "version": PROTOCOL_VERSION,
            "request_id": request_id,
            "type": "broker_result",
            "payload": payload
        }),
    )
}

fn fail_pending(inner: &Inner, reason: &str) {
    if let Ok(mut pending) = inner.pending.lock() {
        for (_, sender) in pending.drain() {
            let _ = sender.send(Err(reason.to_owned()));
        }
    }
}

fn safe_worker_diagnostic(line: &str) -> Option<String> {
    let line = line.trim();
    if line.starts_with("Tara worker API:")
        || line.starts_with("Tara worker API rejected:")
        || line.starts_with("Tara worker API failed:")
        || line.starts_with("Tara runtime startup failed:")
    {
        return Some(line.chars().take(512).collect());
    }
    if line.starts_with("Tara Keychain credential read failed") {
        return Some("Tara worker diagnostic: Keychain credential read failed.".into());
    }
    if line.starts_with("Tara Keychain credential write failed") {
        return Some("Tara worker diagnostic: Keychain credential write failed.".into());
    }
    None
}

fn relay_worker_stderr(bytes: &[u8]) {
    for line in String::from_utf8_lossy(bytes).lines() {
        if let Some(diagnostic) = safe_worker_diagnostic(line) {
            eprintln!("{diagnostic}");
        }
    }
}

fn dispatch_storage_broker(work: impl FnOnce() + Send + 'static) -> std::io::Result<()> {
    std::thread::Builder::new()
        .name("tara-storage-broker".to_owned())
        .spawn(work)
        .map(|_| ())
}

fn spawn_worker(app: tauri::AppHandle, inner: Arc<Inner>) -> Result<(), String> {
    let generation = inner.generation.fetch_add(1, Ordering::SeqCst) + 1;
    let sidecar = app
        .shell()
        .sidecar("tara-worker")
        .map_err(|e| e.to_string())?
        .env("TARA_TAURI_WORKER", "1")
        .set_process_group(true)
        .kill_on_drop(true);
    let runtime_name = if cfg!(target_os = "windows") {
        "llama-server.exe"
    } else {
        "llama-server"
    };
    let sidecar = match app.path().resource_dir() {
        Ok(resources) => sidecar.env(
            "TARA_LLAMA_SERVER",
            resources
                .join("llama")
                .join(runtime_name)
                .to_string_lossy()
                .to_string(),
        ),
        Err(_) => sidecar,
    };
    let (mut events, child) = sidecar.spawn().map_err(|e| e.to_string())?;
    {
        let mut slot = inner.child.lock().map_err(|_| "worker lock unavailable")?;
        if let Some(old) = slot.take() {
            let _ = old.kill();
        }
        *slot = Some(child);
    }
    *inner.alive.lock().map_err(|_| "worker state unavailable")? = true;
    *inner.ready.lock().map_err(|_| "worker state unavailable")? = None;
    let restart_app = app.clone();
    let progress_app = app.clone();
    let restart_inner = inner.clone();
    tauri::async_runtime::spawn(async move {
        let mut pending_bytes = Vec::<u8>::new();
        let mut should_restart = false;
        while let Some(event) = events.recv().await {
            match event {
                CommandEvent::Stdout(bytes) => {
                    if pending_bytes.len().saturating_add(bytes.len()) > MAX_FRAME_BYTES + 1 {
                        should_restart = true;
                        break;
                    }
                    pending_bytes.extend_from_slice(&bytes);
                    while let Some(newline) = pending_bytes.iter().position(|b| *b == b'\n') {
                        let line: Vec<u8> = pending_bytes.drain(..=newline).collect();
                        if line.len() > MAX_FRAME_BYTES + 1 {
                            continue;
                        }
                        let parsed = serde_json::from_slice::<WorkerFrame>(
                            &line[..line.len().saturating_sub(1)],
                        );
                        let Ok(frame) = parsed else {
                            should_restart = true;
                            break;
                        };
                        if frame.version != PROTOCOL_VERSION {
                            should_restart = true;
                            break;
                        }
                        if frame.kind == "hello" {
                            if frame.worker == WORKER_NAME
                                && frame.operations.contains(&"worker.ping".to_owned())
                                && frame.operations.contains(&"legacy.api_request".to_owned())
                                && frame.operations.contains(&"runtime.start".to_owned())
                                && frame
                                    .operations
                                    .contains(&"model.discovery.store".to_owned())
                                && frame.operations.contains(&"model.gguf.plan".to_owned())
                                && frame.operations.contains(&"model.gguf.register".to_owned())
                                && frame
                                    .operations
                                    .contains(&"model.gguf.remove_plan".to_owned())
                                && frame
                                    .operations
                                    .contains(&"model.gguf.unregister".to_owned())
                            {
                                *inner.ready.lock().unwrap() = Some(frame.worker_version);
                                let startup_inner = inner.clone();
                                tauri::async_runtime::spawn(async move {
                                    let _ = worker_request(
                                        &startup_inner,
                                        "runtime.start",
                                        json!({}),
                                        15,
                                    )
                                    .await;
                                });
                            } else {
                                should_restart = true;
                                break;
                            }
                        } else if frame.kind == "broker_request" {
                            let request_id = frame.request_id.clone();
                            if let Some(storage_operation) =
                                frame.operation.strip_prefix("storage.")
                            {
                                // Keychain access and encrypted database migration can block
                                // while macOS waits for authorization. Keep that work off the
                                // stdout reader so worker replies continue to be processed.
                                let storage_operation = storage_operation.to_owned();
                                let storage_request_id = request_id.clone();
                                let storage_payload = frame.payload;
                                let storage_inner = inner.clone();
                                eprintln!("Tara storage broker: operation={storage_operation} stage=started");
                                let storage_started = Instant::now();
                                let spawn_result = dispatch_storage_broker(move || {
                                    let result = if Uuid::parse_str(&storage_request_id).is_err() {
                                        Err("invalid_request".to_owned())
                                    } else {
                                        match storage_operation.split_once('.') {
                                            Some(("media", operation)) => storage::media_operation(
                                                operation,
                                                &storage_payload,
                                            ),
                                            Some(("video", operation)) => storage::video_operation(
                                                operation,
                                                &storage_payload,
                                            ),
                                            Some(("memory", operation)) => {
                                                storage::memory_operation(
                                                    operation,
                                                    &storage_payload,
                                                )
                                            }
                                            _ => Err("unsupported_storage_operation".to_owned()),
                                        }
                                    };
                                    let payload = match result {
                                        Ok(payload) => {
                                            eprintln!("Tara storage broker: operation={storage_operation} status=ok elapsed_ms={}", storage_started.elapsed().as_millis());
                                            payload
                                        }
                                        Err(code) => {
                                            // Keep the user-facing message generic while retaining a
                                            // safe, machine-readable diagnostic for storage failures.
                                            eprintln!("Tara storage broker: operation={storage_operation} status=failed code={code} elapsed_ms={}", storage_started.elapsed().as_millis());
                                            json!({
                                                "ok": false,
                                                "code": code,
                                                "message": "The local encrypted storage request could not be completed."
                                            })
                                        }
                                    };
                                    let _ = write_worker_frame(
                                        &storage_inner,
                                        json!({
                                            "version": PROTOCOL_VERSION,
                                            "request_id": storage_request_id,
                                            "type": "broker_result",
                                            "payload": payload
                                        }),
                                    );
                                });
                                if spawn_result.is_err() {
                                    let _ = write_worker_frame(
                                        &inner,
                                        json!({
                                            "version": PROTOCOL_VERSION,
                                            "request_id": request_id,
                                            "type": "broker_result",
                                            "payload": {
                                                "ok": false,
                                                "code": "resource_limit",
                                                "message": "The local encrypted storage request could not be started."
                                            }
                                        }),
                                    );
                                }
                                continue;
                            }
                            if matches!(
                                frame.operation.as_str(),
                                "filesystem.read_file"
                                    | "filesystem.list_directory"
                                    | "filesystem.search"
                            ) {
                                let result = if Uuid::parse_str(&request_id).is_err() {
                                    Err("invalid_request".to_owned())
                                } else {
                                    match frame.operation.as_str() {
                                        "filesystem.read_file" => read_file_payload(&frame.payload),
                                        "filesystem.list_directory" => {
                                            list_directory_payload(&frame.payload)
                                        }
                                        _ => search_directory_payload(&frame.payload),
                                    }
                                };
                                let payload = result.unwrap_or_else(|_| json!({"ok": false, "message": "That read request is invalid or outside the granted folders."}));
                                let _ = write_worker_frame(
                                    &inner,
                                    json!({
                                        "version": PROTOCOL_VERSION,
                                        "request_id": request_id,
                                        "type": "broker_result",
                                        "payload": payload
                                    }),
                                );
                                continue;
                            }
                            let prompt = match frame.operation.as_str() {
                                "process.open_application" => {
                                    let app_name = frame
                                        .payload
                                        .get("app_name")
                                        .and_then(Value::as_str)
                                        .unwrap_or("")
                                        .trim();
                                    if !app_name.is_empty()
                                        && app_name.len() <= 120
                                        && !app_name.chars().any(char::is_control)
                                        && !app_name.contains('/')
                                        && !app_name.contains('\\')
                                    {
                                        Some((
                                            app_name.to_owned(),
                                            format!("Allow Tara to open {app_name}?"),
                                        ))
                                    } else {
                                        None
                                    }
                                }
                                "filesystem.write_text" => validate_write_target(&frame.payload)
                                    .ok()
                                    .map(|(target, exists)| {
                                        let path = target.to_string_lossy().into_owned();
                                        let action = if exists { "replace" } else { "create" };
                                        (
                                            path.clone(),
                                            format!(
                                                "Allow Tara to {action} this text file?\n{path}"
                                            ),
                                        )
                                    }),
                                "conversation.delete" => {
                                    let title = frame
                                        .payload
                                        .get("title")
                                        .and_then(Value::as_str)
                                        .unwrap_or("");
                                    let id = frame
                                        .payload
                                        .get("conversation_id")
                                        .and_then(Value::as_str)
                                        .unwrap_or("");
                                    if !title.is_empty()
                                        && title.len() <= 160
                                        && !title.chars().any(char::is_control)
                                        && !id.is_empty()
                                        && id.len() <= 80
                                        && id.chars().all(|c| c.is_ascii_alphanumeric() || c == '-')
                                    {
                                        Some((title.to_owned(), format!("Allow Tara to permanently delete “{title}” ({}) and its associated temporary artifacts?", &id[id.len().saturating_sub(8)..])))
                                    } else {
                                        None
                                    }
                                }
                                "conversation.rename" => {
                                    let title = frame
                                        .payload
                                        .get("new_title")
                                        .and_then(Value::as_str)
                                        .unwrap_or("");
                                    let id = frame
                                        .payload
                                        .get("conversation_id")
                                        .and_then(Value::as_str)
                                        .unwrap_or("");
                                    if !title.trim().is_empty()
                                        && title.len() <= 160
                                        && !title.chars().any(char::is_control)
                                        && !id.is_empty()
                                        && id.len() <= 80
                                        && id.chars().all(|c| c.is_ascii_alphanumeric() || c == '-')
                                    {
                                        Some((
                                            title.to_owned(),
                                            format!(
                                                "Allow Tara to rename this conversation to “{}”?",
                                                title.trim()
                                            ),
                                        ))
                                    } else {
                                        None
                                    }
                                }
                                "conversation.merge" => {
                                    let source = frame
                                        .payload
                                        .get("source_title")
                                        .and_then(Value::as_str)
                                        .unwrap_or("");
                                    let destination = frame
                                        .payload
                                        .get("destination_title")
                                        .and_then(Value::as_str)
                                        .unwrap_or("");
                                    let source_id = frame
                                        .payload
                                        .get("source_id")
                                        .and_then(Value::as_str)
                                        .unwrap_or("");
                                    let destination_id = frame
                                        .payload
                                        .get("destination_id")
                                        .and_then(Value::as_str)
                                        .unwrap_or("");
                                    let valid_ids = [source_id, destination_id].iter().all(|id| {
                                        !id.is_empty()
                                            && id.len() <= 80
                                            && id
                                                .chars()
                                                .all(|c| c.is_ascii_alphanumeric() || c == '-')
                                    });
                                    if !source.is_empty()
                                        && source.len() <= 160
                                        && !source.chars().any(char::is_control)
                                        && !destination.is_empty()
                                        && destination.len() <= 160
                                        && !destination.chars().any(char::is_control)
                                        && valid_ids
                                    {
                                        Some((source.to_owned(), format!("Allow Tara to merge “{source}” into “{destination}”?")))
                                    } else {
                                        None
                                    }
                                }
                                "authorization.confirm_once" => {
                                    let question = frame
                                        .payload
                                        .get("question")
                                        .and_then(Value::as_str)
                                        .unwrap_or("");
                                    let label = frame
                                        .payload
                                        .get("label")
                                        .and_then(Value::as_str)
                                        .unwrap_or("");
                                    let scope = frame
                                        .payload
                                        .get("scope")
                                        .and_then(Value::as_str)
                                        .unwrap_or("");
                                    if !question.trim().is_empty()
                                        && question.len() <= 6000
                                        && !label.trim().is_empty()
                                        && label.len() <= 240
                                        && !scope.is_empty()
                                        && scope.len() <= 256
                                        && !question.chars().any(|c| c == '\0')
                                        && !label.chars().any(char::is_control)
                                    {
                                        Some((label.to_owned(), question.to_owned()))
                                    } else {
                                        None
                                    }
                                }
                                _ => None,
                            };
                            if Uuid::parse_str(&request_id).is_err() || prompt.is_none() {
                                let _ = write_worker_frame(
                                    &inner,
                                    json!({
                                        "version": PROTOCOL_VERSION, "request_id": request_id,
                                        "type": "broker_result", "payload": {"ok": false, "message": "The authorization request is invalid or outside the granted scope."}
                                    }),
                                );
                                continue;
                            }
                            let mut pending = inner.authorizations.lock().unwrap();
                            pending.retain(|_, item| {
                                item.created.elapsed() < std::time::Duration::from_secs(300)
                            });
                            if pending.len() >= 64 || pending.contains_key(&request_id) {
                                drop(pending);
                                let _ = write_worker_frame(
                                    &inner,
                                    json!({
                                        "version": PROTOCOL_VERSION, "request_id": request_id,
                                        "type": "broker_result", "payload": {"ok": false, "message": "Too many permission requests are pending."}
                                    }),
                                );
                                continue;
                            }
                            pending.insert(
                                request_id.clone(),
                                PendingAuthorization {
                                    operation: frame.operation.clone(),
                                    payload: frame.payload,
                                    created: Instant::now(),
                                    reply: None,
                                    generation,
                                },
                            );
                            drop(pending);
                            let (target, question) = prompt.unwrap();
                            let _ = progress_app.emit(
                                "permission-request",
                                json!({
                                    "request_id": request_id,
                                    "operation": frame.operation,
                                    "target": target,
                                    "question": question
                                }),
                            );
                        } else if frame.kind == "progress" {
                            let _ = progress_app.emit(
                                "worker-progress",
                                WorkerProgress {
                                    request_id: frame.request_id,
                                    sequence: frame.sequence,
                                    stage: frame.stage,
                                    percent: frame.percent.filter(|value| *value <= 100),
                                    message: frame.message.chars().take(240).collect(),
                                },
                            );
                        } else if let Some(sender) =
                            inner.pending.lock().unwrap().remove(&frame.request_id)
                        {
                            let completed_id = frame.request_id.clone();
                            let result = if frame.kind == "error" {
                                Err(if frame.code.is_empty() {
                                    "internal".to_owned()
                                } else {
                                    frame.code.clone()
                                })
                            } else if frame.kind == "result" {
                                Ok(frame)
                            } else {
                                Err("protocol_error".to_owned())
                            };
                            let _ = progress_app.emit("worker-request-completed", completed_id);
                            let _ = sender.send(result);
                        }
                    }
                }
                CommandEvent::Terminated(_) => {
                    should_restart = true;
                    break;
                }
                CommandEvent::Stderr(bytes) => relay_worker_stderr(&bytes),
                CommandEvent::Error(error) => {
                    eprintln!(
                        "Tara worker process error: {}",
                        error.to_string().chars().take(240).collect::<String>()
                    );
                }
                _ => {}
            }
        }
        if inner.generation.load(Ordering::SeqCst) == generation && should_restart {
            *inner.alive.lock().unwrap() = false;
            *inner.ready.lock().unwrap() = None;
            fail_pending(&inner, "worker_crashed");
            tauri::async_runtime::spawn(async move {
                tokio::time::sleep(std::time::Duration::from_secs(1)).await;
                if restart_inner.generation.load(Ordering::SeqCst) == generation {
                    let _ = spawn_worker(restart_app, restart_inner);
                }
            });
        }
    });
    Ok(())
}

#[cfg(test)]
mod worker_diagnostic_tests {
    use super::{dispatch_storage_broker, safe_worker_diagnostic};
    use std::sync::mpsc;
    use std::time::Duration;

    #[test]
    fn relays_only_bounded_worker_diagnostics_without_request_content() {
        assert_eq!(
            safe_worker_diagnostic(
                "Tara worker API: method=GET route=/api/health status=200 elapsed_ms=5"
            ),
            Some("Tara worker API: method=GET route=/api/health status=200 elapsed_ms=5".into())
        );
        assert_eq!(
            safe_worker_diagnostic(
                "Tara Keychain credential read failed for memory: secret details"
            ),
            Some("Tara worker diagnostic: Keychain credential read failed.".into())
        );
        assert!(safe_worker_diagnostic("user message: please send my key").is_none());
        assert!(
            safe_worker_diagnostic(&format!("Tara worker API failed: {}", "x".repeat(600)))
                .unwrap()
                .len()
                <= 512
        );
    }

    #[test]
    fn storage_broker_work_does_not_block_protocol_reader_progress() {
        let (started_tx, started_rx) = mpsc::channel();
        let (release_tx, release_rx) = mpsc::channel();
        let (finished_tx, finished_rx) = mpsc::channel();
        dispatch_storage_broker(move || {
            started_tx.send(()).unwrap();
            release_rx.recv().unwrap();
            finished_tx.send(()).unwrap();
        })
        .unwrap();
        started_rx.recv_timeout(Duration::from_secs(1)).unwrap();

        // The protocol reader remains free to forward worker replies while
        // this storage call is blocked on an external authorization prompt.
        let (reply_tx, reply_rx) = mpsc::channel();
        reply_tx.send("worker reply").unwrap();
        assert_eq!(reply_rx.recv().unwrap(), "worker reply");

        release_tx.send(()).unwrap();
        finished_rx.recv_timeout(Duration::from_secs(1)).unwrap();
    }
}

#[cfg(all(test, target_os = "macos"))]
mod sidebar_titlebar_tests {
    use super::sidebar_toggle_script;

    #[test]
    fn titlebar_toggle_targets_the_react_hosted_legacy_sidebar() {
        let expanded = sidebar_toggle_script(false);
        let collapsed = sidebar_toggle_script(true);
        assert!(expanded.contains("iframe[data-tara-legacy]"));
        assert!(expanded.contains("'tara:toggle-sidebar'"));
        assert!(expanded.contains("collapsed: false"));
        assert!(collapsed.contains("collapsed: true"));
    }
}

#[tauri::command]
async fn worker_ping(worker: tauri::State<'_, WorkerManager>) -> Result<WorkerStatus, String> {
    let inner = worker.0.clone();
    let version = inner
        .ready
        .lock()
        .map_err(|_| "worker state unavailable")?
        .clone()
        .ok_or("unavailable")?;
    let payload = worker_request(&inner, "worker.ping", json!({}), 3).await?;
    Ok(WorkerStatus {
        status: "ready",
        worker_version: payload
            .get("worker_version")
            .and_then(Value::as_str)
            .unwrap_or(&version)
            .to_owned(),
    })
}

async fn worker_request(
    inner: &Arc<Inner>,
    operation: &str,
    payload: Value,
    timeout_secs: u64,
) -> Result<Value, String> {
    worker_request_with_id(
        inner,
        Uuid::new_v4().to_string(),
        operation,
        payload,
        timeout_secs,
    )
    .await
}

async fn worker_request_with_id(
    inner: &Arc<Inner>,
    request_id: String,
    operation: &str,
    payload: Value,
    timeout_secs: u64,
) -> Result<Value, String> {
    if !*inner.alive.lock().map_err(|_| "worker state unavailable")? {
        return Err("unavailable".into());
    }
    let (sender, receiver) = oneshot::channel();
    inner
        .pending
        .lock()
        .map_err(|_| "worker state unavailable")?
        .insert(request_id.clone(), sender);
    let request = json!({"version": PROTOCOL_VERSION, "request_id": request_id, "operation":operation, "payload":payload, "deadline_ms": timeout_secs * 1000});
    let mut wire = serde_json::to_vec(&request).map_err(|_| "invalid_request")?;
    wire.push(b'\n');
    if wire.len() > MAX_FRAME_BYTES {
        inner
            .pending
            .lock()
            .map_err(|_| "worker state unavailable")?
            .remove(&request_id);
        return Err("resource_limit".into());
    }
    let write = inner
        .child
        .lock()
        .map_err(|_| "worker state unavailable")?
        .as_mut()
        .ok_or("unavailable")?
        .write(&wire);
    if write.is_err() {
        inner
            .pending
            .lock()
            .map_err(|_| "worker state unavailable")?
            .remove(&request_id);
        eprintln!("Tara worker IPC failed: operation={operation} error=write_failed");
        return Err("worker_crashed".into());
    }
    let response =
        tokio::time::timeout(std::time::Duration::from_secs(timeout_secs), receiver).await;
    let _ = inner
        .pending
        .lock()
        .map(|mut pending| pending.remove(&request_id));
    let frame = response
        .map_err(|_| {
            eprintln!("Tara worker IPC failed: operation={operation} error=timeout");
            "timeout"
        })?
        .map_err(|_| "worker_crashed")??;
    Ok(frame.payload)
}

#[derive(Serialize, Deserialize)]
struct LegacyResponse {
    status: u16,
    headers: HashMap<String, String>,
    body: String,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    body_handle: Option<String>,
}

#[tauri::command]
async fn legacy_api_request(
    app: tauri::AppHandle,
    worker: tauri::State<'_, WorkerManager>,
    request_id: String,
    method: String,
    path: String,
    headers: HashMap<String, String>,
    body: Option<String>,
) -> Result<LegacyResponse, String> {
    if Uuid::parse_str(&request_id).is_err()
        || !matches!(method.as_str(), "GET" | "POST" | "DELETE")
        || !path.starts_with("/api/")
        || path.len() > 4096
        || path.chars().any(|c| matches!(c, '\r' | '\n' | '#'))
    {
        return Err("invalid_request".into());
    }
    let body = body.unwrap_or_default();
    if body.len() > 700_000 {
        return Err("resource_limit".into());
    }
    if method == "POST" && path.split('?').next() == Some("/api/clipboard") {
        let data: Value = serde_json::from_str(&body).map_err(|_| "invalid_request")?;
        let text = data
            .get("text")
            .and_then(Value::as_str)
            .ok_or("invalid_request")?;
        if text.len() > 30_000 || text.contains('\0') {
            return Err("resource_limit".into());
        }
        set_clipboard_text(text)?;
        return Ok(LegacyResponse {
            status: 200,
            headers: HashMap::from([("content-type".to_owned(), "application/json".to_owned())]),
            body: json!({"copied": true}).to_string(),
            body_handle: None,
        });
    }
    if let Some((target, question)) = api_permission_intent(&method, &path, &body)? {
        if !request_user_authorization(&app, &worker.0, "api.request", &target, &question).await? {
            return Err("cancelled".into());
        }
    }
    if method == "POST" && path.split('?').next() == Some("/api/models/install") {
        let data: Value = serde_json::from_str(&body).map_err(|_| "invalid_request")?;
        if data.get("model_id").and_then(Value::as_str) == Some("hf_gguf")
            && data.get("provider").and_then(Value::as_str) == Some("llama.cpp")
        {
            let plan = worker_request(&worker.0, "model.gguf.plan", data, 30).await?;
            let job_id = Uuid::new_v4().simple().to_string();
            let job = json!({"job_id":job_id,"model_id":plan.get("id"),"model_name":plan.get("name"),
                "kind":"llama_cpp_pull","status":"queued","phase":"preflight","progress":"Preparing GGUF download…",
                "progress_percent":2,"resumable":false});
            worker
                .0
                .gguf_jobs
                .lock()
                .map_err(|_| "unavailable")?
                .insert(
                    job_id.clone(),
                    GgufJob {
                        state: job.clone(),
                        plan: plan.clone(),
                    },
                );
            start_gguf_download(worker.0.clone(), job_id, plan);
            return Ok(LegacyResponse {
                status: 202,
                headers: HashMap::from([(
                    "content-type".to_owned(),
                    "application/json".to_owned(),
                )]),
                body: job.to_string(),
                body_handle: None,
            });
        }
    }
    if let Some(job_id) = model_install_job_route(&path) {
        let job = worker
            .0
            .gguf_jobs
            .lock()
            .map_err(|_| "unavailable")?
            .get(job_id)
            .map(|entry| entry.state.clone())
            .ok_or("not_found")?;
        return Ok(json_legacy_response(200, job));
    }
    if method == "POST" && (path.ends_with("/cancel") || path.ends_with("/resume")) {
        if let Some(job_id) = model_install_job_route(&path) {
            if path.ends_with("/cancel") {
                cancel_gguf_download(&worker.0, job_id)?;
            } else {
                resume_gguf_download(&worker.0, job_id)?;
            }
            let job = worker
                .0
                .gguf_jobs
                .lock()
                .map_err(|_| "unavailable")?
                .get(job_id)
                .map(|entry| entry.state.clone())
                .ok_or("not_found")?;
            return Ok(json_legacy_response(200, job));
        }
    }
    if method == "POST" && path.split('?').next() == Some("/api/models/uninstall") {
        let data: Value = serde_json::from_str(&body).map_err(|_| "invalid_request")?;
        let model = data.get("model_id").and_then(Value::as_str).unwrap_or("");
        if let Some(model_id) = model.strip_prefix("llama.cpp:") {
            if model_id.is_empty()
                || model_id.len() > 180
                || !model_id
                    .chars()
                    .all(|c| c.is_ascii_alphanumeric() || matches!(c, '-' | '_'))
            {
                return Err("invalid_request".into());
            }
            let plan = worker_request(
                &worker.0,
                "model.gguf.remove_plan",
                json!({"model_id":model_id}),
                30,
            )
            .await?;
            let dir = PathBuf::from(
                plan.get("model_dir")
                    .and_then(Value::as_str)
                    .ok_or("invalid_request")?,
            )
            .canonicalize()
            .map_err(|_| "invalid_request")?;
            let root = dirs::home_dir()
                .ok_or("unavailable")?
                .join(".tara")
                .join("models")
                .join("llama_cpp");
            let allowed_root = if let Ok(custom) = std::env::var("TARA_DATA_DIR") {
                PathBuf::from(custom).join("models").join("llama_cpp")
            } else {
                root
            };
            let allowed_root = allowed_root.canonicalize().map_err(|_| "invalid_request")?;
            if !dir.starts_with(&allowed_root) || dir == allowed_root {
                return Err("invalid_request".into());
            }
            fs::remove_dir_all(&dir).map_err(|_| "model_storage_error")?;
            let result = worker_request(
                &worker.0,
                "model.gguf.unregister",
                json!({"model_id":model_id}),
                30,
            )
            .await?;
            return Ok(LegacyResponse {
                status: 200,
                headers: HashMap::from([(
                    "content-type".to_owned(),
                    "application/json".to_owned(),
                )]),
                body: json!({"removed":true,"model_id":model_id,"result":result}).to_string(),
                body_handle: None,
            });
        }
    }
    if method == "POST" && path.split('?').next() == Some("/api/settings/model-discovery") {
        let request_data: Value = serde_json::from_str(&body).map_err(|_| "invalid_request")?;
        if request_data.get("action").and_then(Value::as_str) == Some("check_now") {
            let report = fetch_model_catalog();
            let stored = worker_request(
                &worker.0,
                "model.discovery.store",
                json!({"report": report}),
                30,
            )
            .await?;
            return Ok(LegacyResponse {
                status: 200,
                headers: HashMap::from([(
                    "content-type".to_owned(),
                    "application/json".to_owned(),
                )]),
                body: stored.to_string(),
                body_handle: None,
            });
        }
    }
    let mut safe_headers = HashMap::new();
    for (key, value) in headers {
        if matches!(
            key.to_ascii_lowercase().as_str(),
            "content-type" | "x-tara-admin-password" | "x-tara-hands-free"
        ) && key.len() < 128
            && value.len() <= 4096
            && !key.chars().any(|c| matches!(c, '\r' | '\n'))
            && !value.chars().any(|c| matches!(c, '\r' | '\n'))
        {
            safe_headers.insert(key, value);
        }
    }
    let payload = worker_request_with_id(
        &worker.0,
        request_id,
        "legacy.api_request",
        json!({
            "method": method, "path": path, "headers": safe_headers, "body": body
        }),
        300,
    )
    .await?;
    let response = parse_legacy_response(&worker, payload)?;
    if method == "GET" && path.split('?').next() == Some("/api/conversations") {
        let count = serde_json::from_str::<Value>(&response.body)
            .ok()
            .and_then(|body| {
                body.get("conversations")
                    .and_then(Value::as_array)
                    .map(Vec::len)
            });
        eprintln!(
            "Tara conversation list API: status={} rows={}",
            response.status,
            count.map_or_else(|| "invalid-response".to_owned(), |rows| rows.to_string())
        );
    }
    Ok(response)
}

fn model_install_job_route(path: &str) -> Option<&str> {
    let route = path.split('?').next()?;
    let rest = route.strip_prefix("/api/models/install/")?;
    let job_id = rest
        .strip_suffix("/cancel")
        .or_else(|| rest.strip_suffix("/resume"))
        .unwrap_or(rest);
    (job_id.len() == 32 && job_id.chars().all(|c| c.is_ascii_hexdigit())).then_some(job_id)
}

fn json_legacy_response(status: u16, value: Value) -> LegacyResponse {
    LegacyResponse {
        status,
        headers: HashMap::from([("content-type".to_owned(), "application/json".to_owned())]),
        body: value.to_string(),
        body_handle: None,
    }
}

fn update_gguf_job(inner: &Arc<Inner>, job_id: &str, fields: Value) {
    if let Ok(mut jobs) = inner.gguf_jobs.lock() {
        if let Some(job) = jobs.get_mut(job_id) {
            if let (Some(current), Some(next)) = (job.state.as_object_mut(), fields.as_object()) {
                current.extend(next.clone());
            }
        }
    }
}

fn start_gguf_download(inner: Arc<Inner>, job_id: String, plan: Value) {
    let worker_inner = inner.clone();
    let failed_job_id = job_id.clone();
    let spawn = std::thread::Builder::new().name("tara-gguf-download".into()).spawn(move || {
        let should_run = worker_inner.gguf_jobs.lock().ok().and_then(|jobs| jobs.get(&job_id).map(|job| job.state["status"] == "queued")).unwrap_or(false);
        if !should_run { return; }
        update_gguf_job(&worker_inner, &job_id, json!({"status":"running","phase":"download","progress":"Downloading model files from Hugging Face…","progress_percent":5,"resumable":true}));
        let result = download_gguf_files(&worker_inner, &job_id, &plan);
        match result {
            Ok(registration) => {
                update_gguf_job(&worker_inner, &job_id, json!({"phase":"register","progress":"Registering checksum-verified model…","progress_percent":90}));
                let worker = WorkerManager(worker_inner.clone());
                match tauri::async_runtime::block_on(worker_request(&worker.0, "model.gguf.register", registration, 60)) {
                    Ok(_) => update_gguf_job(&worker_inner, &job_id, json!({"status":"complete","phase":"ready","progress":"GGUF model is verified, registered, and ready for chat.","progress_percent":100,"resumable":false})),
                    Err(_) => update_gguf_job(&worker_inner, &job_id, json!({"status":"failed","phase":"register","progress":"Files passed checksum verification, but model registration failed.","resumable":true})),
                }
            }
            Err(code) => {
                let cancelled = worker_inner.gguf_jobs.lock().ok().and_then(|jobs| jobs.get(&job_id).map(|job| job.state["status"] == "cancelling")).unwrap_or(false);
                update_gguf_job(&worker_inner, &job_id, if cancelled { json!({"status":"cancelled","phase":"cancelled","progress":"Download cancelled. Partial files are retained and can be resumed.","resumable":true}) } else { json!({"status":"failed","phase":"download","progress":format!("GGUF download failed ({code}); verified partial files are retained.").chars().take(400).collect::<String>(),"resumable":true}) });
            }
        }
        if let Ok(mut children) = worker_inner.gguf_children.lock() { children.remove(&job_id); }
    });
    if spawn.is_err() {
        update_gguf_job(
            &inner,
            &failed_job_id,
            json!({"status":"failed","phase":"download","progress":"Could not start the GGUF download worker; retry is available.","resumable":true}),
        );
    }
}

fn cancel_gguf_download(inner: &Arc<Inner>, job_id: &str) -> Result<(), String> {
    {
        let mut jobs = inner.gguf_jobs.lock().map_err(|_| "unavailable")?;
        let job = jobs.get_mut(job_id).ok_or("not_found")?;
        if job.state["status"] == "queued" {
            job.state["status"] = json!("cancelled");
            job.state["phase"] = json!("cancelled");
            job.state["progress"] = json!("Download cancelled before it started. Partial files are retained and can be resumed.");
            job.state["resumable"] = json!(true);
            return Ok(());
        }
        if job.state["status"] != "running" || job.state["phase"] != "download" {
            return Err("invalid_state".into());
        }
        job.state["status"] = json!("cancelling");
        job.state["progress"] = json!("Cancellation requested; partial files will be retained.");
    }
    if let Some(child) = inner
        .gguf_children
        .lock()
        .map_err(|_| "unavailable")?
        .get(job_id)
    {
        let _ = child.lock().map_err(|_| "unavailable")?.kill();
    }
    Ok(())
}

fn resume_gguf_download(inner: &Arc<Inner>, job_id: &str) -> Result<(), String> {
    let plan = {
        let mut jobs = inner.gguf_jobs.lock().map_err(|_| "unavailable")?;
        let job = jobs.get_mut(job_id).ok_or("not_found")?;
        if !matches!(
            job.state["status"].as_str(),
            Some("cancelled" | "failed" | "interrupted")
        ) {
            return Err("invalid_state".into());
        }
        job.state["status"] = json!("queued");
        job.state["phase"] = json!("preflight");
        job.state["progress"] = json!("Resuming from retained partial files…");
        job.plan.clone()
    };
    start_gguf_download(inner.clone(), job_id.to_owned(), plan);
    Ok(())
}

fn download_gguf_files(inner: &Arc<Inner>, job_id: &str, plan: &Value) -> Result<Value, String> {
    let output = plan
        .get("output_dir")
        .and_then(Value::as_str)
        .ok_or("invalid_request")?;
    let output_dir = PathBuf::from(output);
    fs::create_dir_all(&output_dir).map_err(|_| "model_storage_error")?;
    let files = plan
        .get("files")
        .and_then(Value::as_array)
        .ok_or("invalid_request")?;
    if files.is_empty() || files.len() > 64 {
        return Err("invalid_request".into());
    }
    let mut registered_files = Vec::new();
    let mut primary: Option<(PathBuf, String)> = None;
    let total_bytes = files
        .iter()
        .filter_map(|item| item.get("size_bytes").and_then(Value::as_u64))
        .sum::<u64>()
        + plan
            .get("vision_projector")
            .and_then(|item| item.get("size_bytes"))
            .and_then(Value::as_u64)
            .unwrap_or(0);
    let mut completed_bytes = 0u64;
    let file_count =
        files.len() + usize::from(plan.get("vision_projector").is_some_and(Value::is_object));
    let mut completed_files = 0usize;
    for spec in files {
        let filename = spec
            .get("filename")
            .and_then(Value::as_str)
            .ok_or("invalid_request")?;
        let expected = spec
            .get("sha256")
            .and_then(Value::as_str)
            .ok_or("checksum_unavailable")?;
        if filename.is_empty()
            || !filename
                .chars()
                .all(|c| c.is_ascii_alphanumeric() || matches!(c, '.' | '_' | '-' | '+'))
            || !filename.to_ascii_lowercase().ends_with(".gguf")
            || expected.len() != 64
            || !expected.chars().all(|c| c.is_ascii_hexdigit())
        {
            return Err("invalid_request".into());
        }
        let target = output_dir.join(filename);
        let url = format!(
            "https://huggingface.co/{}/resolve/main/{}",
            plan.get("repo")
                .and_then(Value::as_str)
                .ok_or("invalid_request")?,
            filename
        );
        let temp = target.with_extension("gguf.partial");
        let already_verified = target.is_file()
            && sha256_file(&target).is_ok_and(|digest| digest.eq_ignore_ascii_case(expected));
        if !already_verified {
            run_gguf_curl(inner, job_id, &temp, &url)?;
            let digest = sha256_file(&temp)?;
            if !digest.eq_ignore_ascii_case(expected) {
                let _ = fs::remove_file(&temp);
                return Err("checksum_mismatch".into());
            }
            fs::rename(&temp, &target).map_err(|_| "model_storage_error")?;
        }
        let digest = sha256_file(&target)?;
        let size_bytes = fs::metadata(&target).map_err(|_| "download_failed")?.len();
        registered_files.push(json!({"path":target,"sha256":digest,"size_bytes":size_bytes}));
        completed_bytes = completed_bytes.saturating_add(size_bytes);
        completed_files += 1;
        update_gguf_job(
            inner,
            job_id,
            json!({"progress":format!("Downloaded and verified file {completed_files} of {file_count}…"),
            "progress_percent":if total_bytes>0 { 5 + ((completed_bytes*80/total_bytes).min(80)) as u8 } else { 5 + (completed_files*80/file_count.max(1)) as u8 }}),
        );
        if primary.is_none() {
            primary = Some((target, digest));
        }
    }
    let (model_path, model_sha) = primary.ok_or("invalid_request")?;
    let mut projector_record = Value::Null;
    if let Some(projector) = plan.get("vision_projector").filter(|v| v.is_object()) {
        let filename = projector
            .get("filename")
            .and_then(Value::as_str)
            .ok_or("invalid_request")?;
        let expected = projector
            .get("sha256")
            .and_then(Value::as_str)
            .ok_or("checksum_unavailable")?;
        if filename.is_empty()
            || !filename
                .chars()
                .all(|c| c.is_ascii_alphanumeric() || matches!(c, '.' | '_' | '-' | '+'))
            || !filename.to_ascii_lowercase().ends_with(".gguf")
            || expected.len() != 64
        {
            return Err("invalid_request".into());
        }
        let target = output_dir.join(filename);
        let url = format!(
            "https://huggingface.co/{}/resolve/main/{}",
            plan.get("repo")
                .and_then(Value::as_str)
                .ok_or("invalid_request")?,
            filename
        );
        let temp = target.with_extension("gguf.partial");
        let already_verified = target.is_file()
            && sha256_file(&target).is_ok_and(|digest| digest.eq_ignore_ascii_case(expected));
        if !already_verified {
            run_gguf_curl(inner, job_id, &temp, &url)?;
            let digest = sha256_file(&temp)?;
            if !digest.eq_ignore_ascii_case(expected) {
                let _ = fs::remove_file(&temp);
                return Err("checksum_mismatch".into());
            }
            fs::rename(&temp, &target).map_err(|_| "model_storage_error")?;
        }
        let digest = sha256_file(&target)?;
        projector_record = json!({"path":target,"sha256":digest});
        completed_files += 1;
        completed_bytes = completed_bytes
            .saturating_add(fs::metadata(&target).map_err(|_| "download_failed")?.len());
        update_gguf_job(
            inner,
            job_id,
            json!({"progress":format!("Downloaded and verified file {completed_files} of {file_count}…"),
            "progress_percent":if total_bytes>0 { 5 + ((completed_bytes*80/total_bytes).min(80)) as u8 } else { 5 + (completed_files*80/file_count.max(1)) as u8 }}),
        );
    }
    let registration = json!({"id":plan.get("id"),"name":plan.get("name"),"model_dir":output_dir,
        "path":model_path,"sha256":model_sha,"files":registered_files,
        "vision_projector":if projector_record.is_null(){Value::Null}else{projector_record}});
    Ok(registration)
}

fn run_gguf_curl(
    inner: &Arc<Inner>,
    job_id: &str,
    output: &std::path::Path,
    url: &str,
) -> Result<(), String> {
    let child = Command::new("curl")
        .args([
            "--fail",
            "--location",
            "--silent",
            "--show-error",
            "--connect-timeout",
            "15",
            "--retry",
            "3",
            "--retry-delay",
            "2",
            "--continue-at",
            "-",
            "--output",
        ])
        .arg(output)
        .arg(url)
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .spawn()
        .map_err(|_| "download_unavailable")?;
    let child = Arc::new(Mutex::new(child));
    inner
        .gguf_children
        .lock()
        .map_err(|_| "unavailable")?
        .insert(job_id.to_owned(), child.clone());
    loop {
        let status = child
            .lock()
            .map_err(|_| "unavailable")?
            .try_wait()
            .map_err(|_| "download_failed")?;
        if let Some(status) = status {
            if !status.success() {
                return Err(
                    if status.code() == Some(143) || status.code() == Some(137) {
                        "cancelled"
                    } else {
                        "download_failed"
                    }
                    .into(),
                );
            }
            return Ok(());
        }
        let cancelling = inner
            .gguf_jobs
            .lock()
            .ok()
            .and_then(|jobs| {
                jobs.get(job_id)
                    .map(|job| job.state["status"] == "cancelling")
            })
            .unwrap_or(false);
        if cancelling {
            let _ = child.lock().map_err(|_| "unavailable")?.kill();
        }
        std::thread::sleep(std::time::Duration::from_millis(200));
    }
}

fn sha256_file(path: &std::path::Path) -> Result<String, String> {
    let mut file = File::open(path).map_err(|_| "download_failed")?;
    let mut hasher = Sha256::new();
    let mut buffer = [0u8; 1024 * 1024];
    loop {
        let count = file.read(&mut buffer).map_err(|_| "download_failed")?;
        if count == 0 {
            break;
        }
        hasher.update(&buffer[..count]);
    }
    Ok(format!("{:x}", hasher.finalize()))
}

#[tauri::command]
fn cancel_worker_request(
    worker: tauri::State<'_, WorkerManager>,
    request_id: String,
) -> Result<&'static str, String> {
    if Uuid::parse_str(&request_id).is_err() {
        return Err("invalid_request".into());
    }
    let pending = worker
        .0
        .pending
        .lock()
        .map_err(|_| "unavailable")?
        .contains_key(&request_id);
    if !pending {
        return Ok("completed");
    }
    let frame = json!({"version": PROTOCOL_VERSION, "request_id": request_id, "type":"cancel"});
    let mut bytes = serde_json::to_vec(&frame).map_err(|_| "invalid_request")?;
    bytes.push(b'\n');
    worker
        .0
        .child
        .lock()
        .map_err(|_| "unavailable")?
        .as_mut()
        .ok_or("unavailable")?
        .write(&bytes)
        .map_err(|_| "worker_crashed")?;
    Ok("pending")
}

fn parse_legacy_response(worker: &WorkerManager, payload: Value) -> Result<LegacyResponse, String> {
    let response: LegacyResponse = serde_json::from_value(payload).map_err(|_| "protocol_error")?;
    if let Some(handle) = &response.body_handle {
        if handle.len() != 32 || !handle.chars().all(|c| c.is_ascii_hexdigit()) {
            return Err("protocol_error".into());
        }
        worker
            .0
            .responses
            .lock()
            .map_err(|_| "unavailable")?
            .insert(handle.clone());
    }
    Ok(response)
}

#[tauri::command]
fn legacy_api_body_read(
    worker: tauri::State<'_, WorkerManager>,
    handle: String,
    offset: u64,
    length: usize,
) -> Result<Vec<u8>, String> {
    if length == 0 || length > MAX_RESPONSE_CHUNK {
        return Err("resource_limit".into());
    }
    if !worker
        .0
        .responses
        .lock()
        .map_err(|_| "unavailable")?
        .contains(&handle)
    {
        return Err("invalid_request".into());
    }
    let path = response_path(&handle)?;
    let mut file = File::open(&path).map_err(|_| "unavailable")?;
    use std::io::{Read, Seek, SeekFrom};
    file.seek(SeekFrom::Start(offset))
        .map_err(|_| "unavailable")?;
    let mut bytes = vec![0; length];
    let count = file.read(&mut bytes).map_err(|_| "unavailable")?;
    bytes.truncate(count);
    Ok(bytes)
}

#[tauri::command]
fn legacy_api_body_delete(worker: tauri::State<'_, WorkerManager>, handle: String) {
    if let Ok(mut responses) = worker.0.responses.lock() {
        if responses.remove(&handle) {
            if let Ok(path) = response_path(&handle) {
                let _ = fs::remove_file(path);
            }
        }
    }
}

fn validate_api_target(method: &str, path: &str) -> Result<(), String> {
    if !matches!(method, "GET" | "POST" | "DELETE")
        || !path.starts_with("/api/")
        || path.len() > 4096
        || path.chars().any(|c| matches!(c, '\r' | '\n' | '#'))
    {
        return Err("invalid_request".into());
    }
    Ok(())
}

fn allowed_headers(headers: HashMap<String, String>) -> HashMap<String, String> {
    headers
        .into_iter()
        .filter(|(key, value)| {
            matches!(
                key.to_ascii_lowercase().as_str(),
                "content-type" | "x-tara-admin-password" | "x-tara-hands-free"
            ) && key.len() < 128
                && value.len() <= 4096
                && !key.chars().any(|c| matches!(c, '\r' | '\n'))
                && !value.chars().any(|c| matches!(c, '\r' | '\n'))
        })
        .collect()
}

fn upload_path(upload_id: &str) -> Result<PathBuf, String> {
    if upload_id.len() != 32 || !upload_id.chars().all(|c| c.is_ascii_hexdigit()) {
        return Err("invalid_request".into());
    }
    let root = dirs::home_dir()
        .ok_or("unavailable")?
        .join(".tara/temp/ipc");
    fs::create_dir_all(&root).map_err(|_| "unavailable")?;
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        fs::set_permissions(&root, fs::Permissions::from_mode(0o700)).map_err(|_| "unavailable")?;
    }
    Ok(root.join(format!("{upload_id}.upload")))
}

fn response_path(handle: &str) -> Result<PathBuf, String> {
    if handle.len() != 32 || !handle.chars().all(|c| c.is_ascii_hexdigit()) {
        return Err("invalid_request".into());
    }
    let root = dirs::home_dir()
        .ok_or("unavailable")?
        .join(".tara/temp/ipc");
    Ok(root.join(format!("{handle}.response")))
}

#[tauri::command]
async fn legacy_api_upload_begin(
    app: tauri::AppHandle,
    worker: tauri::State<'_, WorkerManager>,
    method: String,
    path: String,
    headers: HashMap<String, String>,
    total_bytes: u64,
) -> Result<String, String> {
    validate_api_target(&method, &path)?;
    if total_bytes == 0 || total_bytes > MAX_UPLOAD_BYTES {
        return Err("resource_limit".into());
    }
    if let Some((target_label, question)) = api_permission_intent(&method, &path, "")? {
        if !request_user_authorization(&app, &worker.0, "api.request", &target_label, &question)
            .await?
        {
            return Err("cancelled".into());
        }
    }
    let upload_id = Uuid::new_v4().simple().to_string();
    let path_on_disk = upload_path(&upload_id)?;
    let mut options = OpenOptions::new();
    options.write(true).create_new(true);
    #[cfg(unix)]
    {
        use std::os::unix::fs::OpenOptionsExt;
        options.mode(0o600);
    }
    let file = options.open(&path_on_disk).map_err(|_| "unavailable")?;
    worker.0.uploads.lock().map_err(|_| "unavailable")?.insert(
        upload_id.clone(),
        UploadEntry {
            file,
            path: path_on_disk,
            total: total_bytes,
            written: 0,
            method,
            target: path,
            headers: allowed_headers(headers),
        },
    );
    Ok(upload_id)
}

#[tauri::command]
fn legacy_api_upload_chunk(
    worker: tauri::State<'_, WorkerManager>,
    upload_id: String,
    chunk: Vec<u8>,
) -> Result<(), String> {
    if chunk.is_empty() || chunk.len() > MAX_UPLOAD_CHUNK {
        return Err("resource_limit".into());
    }
    let mut uploads = worker.0.uploads.lock().map_err(|_| "unavailable")?;
    let upload = uploads.get_mut(&upload_id).ok_or("invalid_request")?;
    let next = upload.written.saturating_add(chunk.len() as u64);
    if next > upload.total {
        return Err("resource_limit".into());
    }
    upload.file.write_all(&chunk).map_err(|_| "unavailable")?;
    upload.written = next;
    Ok(())
}

#[tauri::command]
async fn legacy_api_upload_finish(
    worker: tauri::State<'_, WorkerManager>,
    upload_id: String,
) -> Result<LegacyResponse, String> {
    let upload = worker
        .0
        .uploads
        .lock()
        .map_err(|_| "unavailable")?
        .remove(&upload_id)
        .ok_or("invalid_request")?;
    let UploadEntry {
        file,
        path,
        total,
        written,
        method,
        target,
        headers,
    } = upload;
    let result: Result<LegacyResponse, String> = if written != total {
        Err("invalid_request".to_owned())
    } else if file.sync_all().is_err() {
        Err("unavailable".to_owned())
    } else {
        let payload = worker_request_with_id(
            &worker.0,
            upload_id.clone(),
            "legacy.api_request",
            json!({"method": method, "path": target, "headers": headers, "body_handle": upload_id}),
            300,
        )
        .await;
        match payload {
            Ok(value) => parse_legacy_response(&worker, value),
            Err(error) => Err(error),
        }
    };
    drop(file);
    let _ = fs::remove_file(path);
    result
}

#[tauri::command]
fn legacy_api_upload_abort(worker: tauri::State<'_, WorkerManager>, upload_id: String) {
    if let Ok(mut uploads) = worker.0.uploads.lock() {
        if let Some(upload) = uploads.remove(&upload_id) {
            drop(upload.file);
            let _ = fs::remove_file(upload.path);
        }
    }
}

#[tauri::command]
fn restart_worker(
    app: tauri::AppHandle,
    worker: tauri::State<'_, WorkerManager>,
) -> Result<(), String> {
    let inner = worker.0.clone();
    fail_pending(&inner, "worker_crashed");
    spawn_worker(app, inner)
}

pub fn run() {
    let worker = WorkerManager(Arc::new(Inner {
        child: Mutex::new(None),
        pending: Mutex::new(HashMap::new()),
        ready: Mutex::new(None),
        alive: Mutex::new(false),
        generation: AtomicU64::new(0),
        uploads: Mutex::new(HashMap::new()),
        responses: Mutex::new(std::collections::HashSet::new()),
        authorizations: Mutex::new(HashMap::new()),
        gguf_jobs: Mutex::new(HashMap::new()),
        gguf_children: Mutex::new(HashMap::new()),
    }));
    let shutdown_worker = worker.clone();
    let startup_worker = worker.clone();
    tauri::Builder::default()
        .plugin(tauri_plugin_shell::init())
        .manage(worker.clone())
        .invoke_handler(tauri::generate_handler![
            worker_ping,
            permission_decide,
            cancel_worker_request,
            restart_worker,
            legacy_api_request,
            legacy_api_body_read,
            legacy_api_body_delete,
            legacy_api_upload_begin,
            legacy_api_upload_chunk,
            legacy_api_upload_finish,
            legacy_api_upload_abort
        ])
        .setup(move |app| {
            spawn_worker(app.handle().clone(), startup_worker.0.clone())
                .map_err(std::io::Error::other)?;
            #[cfg(target_os = "macos")]
            if let Some(window) = app.get_webview_window("main") {
                install_sidebar_titlebar_accessory(&window).map_err(std::io::Error::other)?;
            }
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("failed to build Tara desktop")
        .run(move |_app, event| {
            if matches!(event, RunEvent::Exit | RunEvent::ExitRequested { .. }) {
                shutdown_worker.0.generation.fetch_add(1, Ordering::SeqCst);
                if let Ok(mut child) = shutdown_worker.0.child.lock() {
                    if let Some(mut child) = child.take() {
                        let shutdown = json!({
                            "version": PROTOCOL_VERSION,
                            "request_id": Uuid::new_v4().simple().to_string(),
                            "operation": "worker.shutdown",
                            "payload": {}
                        });
                        if let Ok(mut frame) = serde_json::to_vec(&shutdown) {
                            frame.push(b'\n');
                            let _ = child.write(&frame);
                        }
                        std::thread::sleep(std::time::Duration::from_millis(350));
                        let _ = child.kill();
                    }
                }
                fail_pending(&shutdown_worker.0, "cancelled");
                if let Ok(mut uploads) = shutdown_worker.0.uploads.lock() {
                    for (_, upload) in uploads.drain() {
                        drop(upload.file);
                        let _ = fs::remove_file(upload.path);
                    }
                }
            }
        });
}

#[cfg(test)]
mod api_permission_tests {
    use super::{api_permission_intent, model_candidate, model_install_job_route};
    use serde_json::json;

    #[test]
    fn conversation_delete_permission_names_the_saved_chat() {
        let (target, question) = api_permission_intent(
            "DELETE",
            "/api/conversations/chat-123456789",
            r#"{"title":"A saved chat"}"#,
        )
        .unwrap()
        .unwrap();

        assert_eq!(target, "conversation “A saved chat” (23456789)");
        assert!(question.contains("permanently delete this saved conversation"));
        assert!(question.contains("generated files not downloaded"));
        assert!(question.contains("A saved chat"));
    }

    #[test]
    fn conversation_delete_rejects_invalid_ids_and_titles() {
        assert!(api_permission_intent("DELETE", "/api/conversations/bad/id", "{}").is_err());
        assert!(api_permission_intent(
            "DELETE",
            "/api/conversations/chat-1",
            r#"{"title":"bad\ntitle"}"#,
        )
        .is_err());
    }

    #[test]
    fn gguf_install_permission_requires_valid_repo_quant_and_explicit_terms() {
        let (target, question) = api_permission_intent(
            "POST",
            "/api/models/install",
            r#"{"model_id":"hf_gguf","repo":"owner/model-q4","quant":"Q4_K_M","accepted_terms":true}"#,
        )
        .unwrap()
        .unwrap();
        assert_eq!(target, "Hugging Face GGUF owner/model-q4 (Q4_K_M)");
        assert!(question.contains("Hugging Face GGUF"));
        assert!(question.contains("download this reviewed GGUF model"));

        for body in [
            r#"{"model_id":"hf_gguf","repo":"../model","quant":"Q4_K_M","accepted_terms":true}"#,
            r#"{"model_id":"hf_gguf","repo":"owner/model","quant":"Q9_K_M","accepted_terms":true}"#,
            r#"{"model_id":"hf_gguf","repo":"owner/model","quant":"Q4_K_M","accepted_terms":false}"#,
        ] {
            assert!(api_permission_intent("POST", "/api/models/install", body).is_err());
        }
    }

    #[test]
    fn gguf_job_routes_accept_status_cancel_and_resume_only_for_uuid_hex_ids() {
        let id = "0123456789abcdef0123456789abcdef";
        assert_eq!(
            model_install_job_route(&format!("/api/models/install/{id}")),
            Some(id)
        );
        assert_eq!(
            model_install_job_route(&format!("/api/models/install/{id}/cancel")),
            Some(id)
        );
        assert_eq!(
            model_install_job_route(&format!("/api/models/install/{id}/resume?source=ui")),
            Some(id)
        );
        assert_eq!(
            model_install_job_route("/api/models/install/not-a-job"),
            None
        );
        assert_eq!(
            model_install_job_route("/api/models/install/0123456789abcdef0123456789abcdeg"),
            None
        );
    }

    #[test]
    fn rust_catalog_keeps_permissive_license_and_gguf_integrity_metadata() {
        let info = json!({
            "id":"owner/model-q4", "pipeline_tag":"text-generation", "downloads":42,
            "lastModified":"2026-12-01T00:00:00Z", "usedStorage":1234, "gated":false,
            "cardData":{"license":"apache-2.0"}, "tags":["license:apache-2.0"],
            "siblings":[{"rfilename":"model-Q4_K_M.gguf","size":1000,
                "lfs":{"size":1000,"oid":"sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"}},
                {"rfilename":"mmproj-model-f16.gguf","size":500,
                "lfs":{"size":500,"oid":"sha256:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"}}]
        });
        let candidate = model_candidate(&info, "Text generation", "text-generation").unwrap();
        assert_eq!(candidate["license"], "apache-2.0");
        assert_eq!(candidate["gguf_variants"][0]["quant"], "Q4_K_M");
        assert_eq!(
            candidate["gguf_variants"][0]["files"][0]["sha256"],
            "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
        );
        assert_eq!(
            candidate["vision_projectors"][0]["filename"],
            "mmproj-model-f16.gguf"
        );
        assert_eq!(
            candidate["vision_projectors"][0]["sha256"],
            "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
        );

        let restricted =
            json!({"id":"owner/restricted","gated":true,"cardData":{"license":"apache-2.0"}});
        assert!(model_candidate(&restricted, "Text generation", "text-generation").is_none());

        let recent_hub_schema = json!({
            "id":"ggml-org/SmolVLM-256M-Instruct-GGUF", "gated":false,
            "cardData":{"license":"apache-2.0"},
            "siblings":[
                {"rfilename":"SmolVLM-Q8_0.gguf","size":175054528,
                 "lfs":{"size":175054528,"sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"}},
                {"rfilename":"mmproj-SmolVLM-Q8_0.gguf","size":103769856,
                 "lfs":{"size":103769856,"sha256":"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"}}
            ]
        });
        let vision = model_candidate(&recent_hub_schema, "Image-text-to-text", "image-text-to-text").unwrap();
        assert_eq!(vision["gguf_variants"][0]["quant"], "Q8_0");
        assert_eq!(vision["gguf_variants"][0]["size_bytes"], 175054528);
        assert_eq!(vision["gguf_variants"][0]["files"][0]["sha256"], "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa");
        assert_eq!(vision["vision_projectors"][0]["sha256"], "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb");
    }
}

#[cfg(test)]
mod model_catalog_query_tests {
    use super::model_catalog_query;

    #[test]
    fn smolvlm_search_does_not_filter_repositories_without_pipeline_tags() {
        let query = model_catalog_query(8, 9, "image-text-to-text");
        assert!(query.contains("search=SmolVLM"));
        assert!(!query.contains("pipeline_tag="));
        assert!(query.contains("limit=30"));

        let vision_task = model_catalog_query(6, 9, "image-text-to-text");
        assert!(vision_task.contains("pipeline_tag=image-text-to-text"));
    }
}
