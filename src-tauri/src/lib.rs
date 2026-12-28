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
        atomic::{AtomicBool, AtomicU64, Ordering},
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

mod authority;
mod model_activity;
mod parallel_video;
mod storage;

fn diagnostic_record(operation: &str, event: &str, details: Value) {
    // Only pass operational metadata here, never request bodies or credentials.
    let Ok(root) = storage::data_root() else {
        return;
    };
    if fs::create_dir_all(&root).is_err() {
        return;
    }
    let mut options = OpenOptions::new();
    options.create(true).append(true);
    #[cfg(unix)]
    {
        use std::os::unix::fs::OpenOptionsExt;
        options.mode(0o600);
    }
    let Ok(mut file) = options.open(root.join("diagnostics.jsonl")) else {
        return;
    };
    let timestamp = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|d| d.as_secs_f64())
        .unwrap_or_default();
    let row = json!({"timestamp_unix":timestamp,"component":"tauri","pid":std::process::id(),
        "operation":operation,"event":event,"details":details});
    if let Ok(mut bytes) = serde_json::to_vec(&row) {
        bytes.push(b'\n');
        let _ = file.write_all(&bytes);
    }
}

fn redact_diagnostic_text(text: &str) -> String {
    static PATTERNS: std::sync::OnceLock<Vec<regex::Regex>> = std::sync::OnceLock::new();
    let patterns = PATTERNS.get_or_init(|| [
        r"(?i)bearer\s+[a-z0-9._~+/=-]+",
        r"(?i)(api[_-]?key|access[_-]?token|refresh[_-]?token|token|password|passwd|secret|authorization|cookie)\s*[:=]\s*[^\s,;&]+",
        r"(?i)https?://[^/\s:@]+:[^/\s@]+@",
    ].iter().filter_map(|pattern| regex::Regex::new(pattern).ok()).collect());
    patterns.iter().fold(text.to_owned(), |value, pattern| {
        pattern.replace_all(&value, "[redacted]").into_owned()
    })
}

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
                && candidate["gguf_variants"]
                    .as_array()
                    .is_some_and(|rows| !rows.is_empty())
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
        "https://huggingface.co/api/models?sort=downloads&direction=-1&limit=30&search=SmolVLM"
            .to_owned()
    } else {
        let mut url = format!("https://huggingface.co/api/models?pipeline_tag={task_tag}&sort=downloads&direction=-1&limit=12");
        if index == task_count.saturating_sub(2) {
            url.push_str("&search=GGUF");
        }
        url
    }
}

fn enrich_model_gguf_metadata(candidate: &mut Value, task_name: &str, task_tag: &str) {
    let Some(repo) = candidate["id"].as_str() else {
        return;
    };
    let url = format!("https://huggingface.co/api/models/{repo}?blobs=true");
    let payload = Command::new("curl")
        .args([
            "--silent",
            "--show-error",
            "--fail",
            "--location",
            "--connect-timeout",
            "3",
            "--max-time",
            "6",
            "--max-filesize",
            "4000000",
            "--user-agent",
            "Tara-Model-Discovery/1.0",
            &url,
        ])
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
                .or_else(|| {
                    sibling
                        .get("lfs")
                        .and_then(|v| v.get("sha256"))
                        .and_then(Value::as_str)
                        .filter(|hex| hex.len() == 64 && hex.chars().all(|c| c.is_ascii_hexdigit()))
                });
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
            .or_else(|| {
                sibling
                    .get("lfs")
                    .and_then(|v| v.get("sha256"))
                    .and_then(Value::as_str)
                    .filter(|hex| hex.len() == 64 && hex.chars().all(|c| c.is_ascii_hexdigit()))
            });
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
        "(() => {{ document.dispatchEvent(new CustomEvent('tara:toggle-sidebar', {{ detail: {{ collapsed: {collapsed} }} }})); }})()"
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
    #[serde(default)]
    remaining_seconds: Option<u64>,
    #[serde(default)]
    elapsed_seconds: Option<u64>,
}

#[derive(Clone, Serialize)]
struct WorkerProgress {
    request_id: String,
    sequence: u64,
    stage: String,
    percent: Option<u8>,
    message: String,
    remaining_seconds: Option<u64>,
    elapsed_seconds: Option<u64>,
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
    parallel_coordinators: Mutex<std::collections::HashSet<String>>,
    parallel_jobs: Mutex<HashMap<String, ParallelUiJob>>,
    scene_qualification: Mutex<Option<String>>,
    scene_qualification_cancelled: AtomicBool,
}

struct ParallelUiJob {
    project_id: String,
    finished: bool,
    error: Option<String>,
}

#[derive(Clone, Serialize, Deserialize)]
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


struct UploadEntry {
    file: File,
    path: PathBuf,
    total: u64,
    written: u64,
    method: String,
    target: String,
    headers: HashMap<String, String>,
}

struct MediaDownloadTransfer {
    output_path: PathBuf,
    staging_path: PathBuf,
    file: File,
}

#[derive(Default)]
struct MediaDownloadTransfers(Mutex<HashMap<String, MediaDownloadTransfer>>);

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
    let data = authority::read_settings()?;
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
    let started = std::time::Instant::now();
    let mut visited_entries = 0usize;
    let mut interrupted = false;
    while let Some(directory) = directories.pop() {
        let Ok(entries) = fs::read_dir(directory) else {
            continue;
        };
        for entry in entries.filter_map(Result::ok) {
            visited_entries += 1;
            if visited_entries > 10_000 || started.elapsed() > std::time::Duration::from_secs(60) {
                interrupted = true;
                break;
            }
            let name = entry.file_name().to_string_lossy().into_owned();
            if name.starts_with('.') || name == "node_modules" {
                continue;
            }
            let Ok(kind) = entry.file_type() else {
                continue;
            };
            // A broad folder grant must not make protected descendants readable.
            let Ok(target) = entry.path().canonicalize() else {
                continue;
            };
            if !target.starts_with(&root)
                || is_protected_path(&target)
                || configured_access_for(&target)?.is_none()
            {
                continue;
            }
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
        if interrupted || visited_files > 500 || output.len() >= 40 {
            break;
        }
    }
    let mut text = output.join("\n");
    if interrupted {
        text.push_str("\nSearch stopped at the time or entry limit. Try a narrower folder.");
    }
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
    if route == "/api/operation-log" && matches!(method, "GET" | "DELETE") {
        return Ok(None);
    }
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
            let storyboard_content = route
                .strip_prefix("/api/storyboard/assets/")
                .and_then(|rest| rest.strip_suffix("/content"))
                .is_some_and(|id| id.len() == 64 && id.chars().all(|c| c.is_ascii_hexdigit()));
            let known_read = matches!(
                route,
                "/api/health"
                    | "/api/media"
                    | "/api/video/characters/bin"
                    | "/api/preferences"
                    | "/api/settings"
                    | "/api/settings/model-discovery"
                    | "/api/models/setup"
                    | "/api/models/activity"
                    | "/api/history"
                    | "/api/conversations"
                    | "/api/memory"
                    | "/api/video/projects"
                    | "/api/video/characters"
                    | "/api/video/languages"
                    | "/api/video/rules"
                    | "/api/pipelines/queue"
                    | "/api/image-studio/model"
                    | "/api/operation-log"
            ) || media_content
                || artifact_content
                || storyboard_content
                || one_segment_id("/api/image-studio/jobs/")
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
    if route == "/api/settings/voice-mode" && method == "POST" {
        let data: Value = serde_json::from_str(body).map_err(|_| "invalid_request")?;
        if !matches!(
            data.get("mode").and_then(Value::as_str),
            Some("profiles" | "open")
        ) || data
            .get("password")
            .and_then(Value::as_str)
            .is_none_or(str::is_empty)
        {
            return Err("invalid_request".into());
        }
        // The service verifies the supplied admin password for this setting.
        // A second one-time approval prompt would duplicate that authorization.
        return Ok(None);
    }
    if route == "/api/voice/preview" && method == "POST" {
        let data: Value = serde_json::from_str(body).map_err(|_| "invalid_request")?;
        let valid_voice = data
            .get("voice")
            .and_then(Value::as_str)
            .is_some_and(|voice| {
                !voice.trim().is_empty()
                    && voice.len() <= 160
                    && !voice.chars().any(char::is_control)
            });
        if !valid_voice {
            return Err("invalid_request".into());
        }
        // Voice preview invokes local macOS text-to-speech only. It does not
        // capture audio or contact a remote service, so it needs no approval.
        return Ok(None);
    }
    if route == "/api/video/generate" && method == "POST" {
        let data: Value = serde_json::from_str(body).map_err(|_| "invalid_request")?;
        let project_id = data.get("project_id").and_then(Value::as_str).ok_or("invalid_request")?;
        let mode = data.get("execution_mode").and_then(Value::as_str).unwrap_or("current");
        if Uuid::parse_str(project_id).is_err() || !matches!(mode, "auto" | "current" | "fast" | "parallel") {
            return Err("invalid_request".into());
        }
        // Generate is an explicit local action in Video Studio. The project and
        // output location are resolved and validated by the generation service.
        return Ok(None);
    }
    if method == "POST" && matches!(route,
        "/api/video/projects/activity" | "/api/video/projects/reset-generation") {
        let data: Value = serde_json::from_str(body).map_err(|_| "invalid_request")?;
        let project_id = data.get("project_id").and_then(Value::as_str).ok_or("invalid_request")?;
        if Uuid::parse_str(project_id).is_err()
            || (route.ends_with("/reset-generation") && !data.get("clear_prompt").is_some_and(Value::is_boolean)) {
            return Err("invalid_request".into());
        }
        // Activity is read only. Reset is part of the explicit Generate prompt
        // or Start fresh action; the service validates project ownership and activity.
        return Ok(None);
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
            | "/api/models/audio/download"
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
                | "/api/storyboard"
                | "/api/media/upload"
                | "/api/image-studio/generate"
                | "/api/charts/stage"
                | "/api/conversations"
                | "/api/conversations/rename"
                | "/api/video/projects"
                | "/api/video/projects/update"
                | "/api/video/production"
                | "/api/video/prompt"
                | "/api/video/story-plan"
                | "/api/video/segments/prompt"
                | "/api/video/characters"
                | "/api/video/characters/generate"
                | "/api/video/characters/voice-preview"
                | "/api/video/languages"
                | "/api/video/settings"
                | "/api/video/subtitles"
                | "/api/video/segments/update"
                | "/api/preferences"
                | "/api/settings/context"
                | "/api/settings/model-capabilities"
                | "/api/settings/voice-mode"
                | "/api/settings/web-permission"
                | "/api/settings/web-search"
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
            || route.strip_prefix("/api/image-studio/jobs/").and_then(|rest| rest.strip_suffix("/cancel")).is_some_and(|id| id.len() == 32 && id.chars().all(|c| c.is_ascii_hexdigit()))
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
    if method == "DELETE" && route.starts_with("/api/conversations/")
        && !is_conversation_delete_route(route) && !is_message_pair_delete_route(route)
    {
        return Err("invalid_request".into());
    }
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
            regex::Regex::new(r"^(?:Q[2-8](?:_K(?:_[SML])?|_[0-9])|(?:UD-)?IQ[1-4]_[A-Z]{1,3})$")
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
    } else if method == "DELETE" && is_message_pair_delete_route(route) {
        "saved message pair".to_owned()
    } else if method == "DELETE" && is_conversation_delete_route(route) {
        let id = route.trim_start_matches("/api/conversations/");
        if id.is_empty()
            || id.len() > 80
            || !id.chars().all(|c| c.is_ascii_alphanumeric() || matches!(c, '-' | '_'))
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
        format!("conversation “{}”", title.trim())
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
        if data.get("review_only").and_then(Value::as_bool) == Some(true) {
            if project_id.is_empty()
                || project_id.len() > 80
                || !project_id
                    .chars()
                    .all(|c| c.is_ascii_alphanumeric() || c == '-')
            {
                return Err("invalid_request".into());
            }
            return Ok(Some((
                format!("video project {project_id}, export {export_index}"),
                "Allow Tara to review and repair this saved video using local models?".to_owned(),
            )));
        }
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
        if data.get("review_only").and_then(Value::as_bool) == Some(true) {
            "review and repair this saved video using local models"
        } else {
            "regenerate this selected video section using the local video model"
        }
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
    } else if method == "DELETE" && is_message_pair_delete_route(route) {
        "permanently delete this saved message pair"
    } else if method == "DELETE" && is_conversation_delete_route(route) {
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
    Ok(Some((target.clone(), format!("Allow Tara to {action} ({target})?"))))
}

fn is_conversation_delete_route(route: &str) -> bool {
    route
        .strip_prefix("/api/conversations/")
        .is_some_and(|id| !id.is_empty() && !id.contains('/'))
}

fn is_message_pair_delete_route(route: &str) -> bool {
    let Some(rest) = route.strip_prefix("/api/conversations/") else {
        return false;
    };
    let mut parts = rest.split('/');
    let Some(conversation_id) = parts.next() else {
        return false;
    };
    let Some("messages") = parts.next() else {
        return false;
    };
    let Some(episode_id) = parts.next() else {
        return false;
    };
    parts.next().is_none()
        && !conversation_id.is_empty()
        && conversation_id.len() <= 80
        && conversation_id
            .chars()
            .all(|c| c.is_ascii_alphanumeric() || matches!(c, '-' | '_'))
        && episode_id.parse::<u64>().is_ok_and(|id| id > 0)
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
    decide_permission(&worker.0, request_id, decision).await
}

async fn decide_permission(
    inner: &Arc<Inner>,
    request_id: String,
    decision: String,
) -> Result<(), String> {
    if Uuid::parse_str(&request_id).is_err() || !matches!(decision.as_str(), "once" | "cancel") {
        return Err("invalid_request".into());
    }
    let mut pending = inner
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
    if pending.generation != inner.generation.load(Ordering::SeqCst)
        || !*inner.alive.lock().map_err(|_| "unavailable")?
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
            "tool.confirm" => {
                let name = pending.payload.get("name").and_then(Value::as_str).unwrap_or("").to_owned();
                let allowed = tokio::task::spawn_blocking(move || authority::tool_allowed(&name))
                    .await.ok().and_then(Result::ok).unwrap_or(false);
                payload = if allowed {
                    json!({"ok":true,"message":"Approved for this action."})
                } else {
                    json!({"ok":false,"message":"This skill is disabled or unavailable."})
                };
            }
            "conversation.delete"
            | "conversation.merge"
            | "conversation.rename"
            => {
                payload = json!({"ok": true, "message": "Approved once for this exact conversation operation."});
            }
            _ => {
                payload = json!({"ok": false, "message": "This permission request is no longer supported."})
            }
        }
    }
    write_worker_frame(
        &inner,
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

fn operation_log_query_value(path: &str, key: &str) -> Option<String> {
    path.split_once('?')?.1.split('&').find_map(|part| {
        let (name, value) = part.split_once('=')?;
        if name != key { return None; }
        let value = value.replace('+', " ");
        let bytes = value.as_bytes();
        let mut decoded = Vec::with_capacity(bytes.len());
        let mut index = 0;
        while index < bytes.len() {
            if bytes[index] == b'%' && index + 2 < bytes.len() {
                if let Ok(hex) = u8::from_str_radix(std::str::from_utf8(&bytes[index + 1..index + 3]).ok()?, 16) {
                    decoded.push(hex);
                    index += 3;
                    continue;
                }
            }
            decoded.push(bytes[index]);
            index += 1;
        }
        String::from_utf8(decoded).ok()
    })
}

fn operation_log_request(method: &str, path: &str) -> Result<LegacyResponse, String> {
    let log_path = storage::data_root()?.join("operation-log.jsonl");
    let mut rows = Vec::<Value>::new();
    if let Ok(contents) = fs::read_to_string(&log_path) {
        rows.extend(contents.lines().filter_map(|line| serde_json::from_str::<Value>(line).ok())
            .filter(|row| row.is_object() && row["id"].is_string()));
    }
    if method == "GET" {
        let item_id = operation_log_query_value(path, "item_id").unwrap_or_default();
        let activity = operation_log_query_value(path, "activity").unwrap_or_default();
        let event_id = operation_log_query_value(path, "event_id").unwrap_or_default();
        rows.retain(|row| (item_id.is_empty() || row["item_id"] == item_id)
            && (activity.is_empty() || row["activity"] == activity)
            && (event_id.is_empty() || row["id"] == event_id));
        let bytes = fs::metadata(&log_path).map(|metadata| metadata.len()).unwrap_or(0);
        return Ok(json_legacy_response(200, json!({"events":rows,"bytes":bytes})));
    }
    if method != "DELETE" { return Ok(json_legacy_response(405, json!({"error":"method_not_allowed"}))); }
    let event_id = operation_log_query_value(path, "event_id").unwrap_or_default();
    let item_id = operation_log_query_value(path, "item_id").unwrap_or_default();
    let activity = operation_log_query_value(path, "activity").unwrap_or_default();
    let all = operation_log_query_value(path, "all").is_some_and(|value| value == "true");
    let before = rows.len();
    rows.retain(|row| !(all || (!event_id.is_empty() && row["id"] == event_id)
        || (!item_id.is_empty() && row["item_id"] == item_id)
        || (!activity.is_empty() && row["activity"] == activity)));
    let deleted = before - rows.len();
    if deleted > 0 {
        let temp = log_path.with_extension("jsonl.tmp");
        let mut file = File::create(&temp).map_err(|_| "operation_log_write_failed")?;
        for row in &rows {
            serde_json::to_writer(&mut file, row).map_err(|_| "operation_log_write_failed")?;
            file.write_all(b"\n").map_err(|_| "operation_log_write_failed")?;
        }
        file.sync_all().map_err(|_| "operation_log_write_failed")?;
        fs::rename(&temp, &log_path).map_err(|_| "operation_log_write_failed")?;
    }
    let bytes = fs::metadata(&log_path).map(|metadata| metadata.len()).unwrap_or(0);
    Ok(json_legacy_response(200, json!({"deleted":deleted,"bytes":bytes})))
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
                                && frame.operations.contains(&"conversation.list".to_owned())
                                && frame
                                    .operations
                                    .contains(&"conversation.history".to_owned())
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
                                *inner.ready.lock().unwrap_or_else(|error| error.into_inner()) = Some(frame.worker_version);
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
                            if frame.operation.starts_with("settings.") || frame.operation.starts_with("job.") || matches!(frame.operation.as_str(), "tool.catalog" | "tool.check" | "media.import" | "media.delete") {
                                let operation = frame.operation.clone();
                                let payload = frame.payload;
                                let broker_inner = inner.clone();
                                let broker_id = request_id.clone();
                                let fallback_id = request_id.clone();
                                let dispatched = dispatch_storage_broker(move || {
                                    let result = if Uuid::parse_str(&broker_id).is_err() {
                                        Err("invalid_request".to_owned())
                                    } else {
                                        match operation.as_str() {
                                            op if op.starts_with("job.") => authority::job_operation(&op[4..], &payload),
                                            "settings.load" => authority::settings_operation("load", &payload),
                                            "settings.update" => authority::settings_operation("update", &payload),
                                            "settings.voice_mode" => authority::settings_operation("voice_mode", &payload),
                                            "media.import" => authority::import_media(&payload),
                                            "media.delete" => authority::delete_media(&payload),
                                            "tool.catalog" => authority::tool_catalog(),
                                            "tool.check" => payload.get("name").and_then(Value::as_str)
                                                .ok_or("invalid_request".to_owned())
                                                .and_then(authority::tool_allowed)
                                                .map(|allowed| json!({"ok":allowed})),
                                            _ => Err("unsupported_operation".to_owned()),
                                        }
                                    };
                                    let response = result.unwrap_or_else(|_| json!({"ok":false,"message":"The host denied this request."}));
                                    let _ = write_worker_frame(&broker_inner, json!({
                                        "version":PROTOCOL_VERSION,"request_id":broker_id,"type":"broker_result","payload":response
                                    }));
                                });
                                if dispatched.is_err() {
                                    let _ = write_worker_frame(&inner, json!({"version":PROTOCOL_VERSION,
                                        "request_id":fallback_id,"type":"broker_result","payload":{"ok":false,"message":"Host unavailable."}}));
                                }
                                continue;
                            }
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
                                #[cfg(debug_assertions)]
                                eprintln!("Tara storage broker: operation={storage_operation} stage=started");
                                let storage_started = Instant::now();
                                let spawn_result = dispatch_storage_broker(move || {
                                    let result = if Uuid::parse_str(&storage_request_id).is_err() {
                                        Err("invalid_request".to_owned())
                                    } else {
                                        match storage_operation.split_once('.') {
                                            Some(("media", operation))
                                                if !operation.starts_with("parallel_") && !matches!(operation, "add" | "delete_permanently") =>
                                            {
                                                storage::media_operation(
                                                    operation,
                                                    &storage_payload,
                                                )
                                            }
                                            Some(("video", operation))
                                                if !operation.starts_with("parallel_") =>
                                            {
                                                storage::video_operation(
                                                    operation,
                                                    &storage_payload,
                                                )
                                            }
                                            Some(("memory", operation)) if !matches!(operation, "set_skill_enabled" | "set_web_permission" | "set_approval" | "add_skill") => {
                                                storage::memory_operation(
                                                    operation,
                                                    &storage_payload,
                                                )
                                            }
                                            Some(("parallel", "asset_get")) => {
                                                (|| -> Result<Value, String> {
                                                    let run_id = storage_payload
                                                        .get("run_id")
                                                        .and_then(Value::as_str)
                                                        .ok_or("invalid_request")?;
                                                    let task_id = storage_payload
                                                        .get("task_id")
                                                        .and_then(Value::as_str)
                                                        .ok_or("invalid_request")?;
                                                    let asset_id = storage_payload
                                                        .get("asset_id")
                                                        .and_then(Value::as_str)
                                                        .ok_or("invalid_request")?;
                                                    let content_hash = storage_payload
                                                        .get("content_hash")
                                                        .and_then(Value::as_str)
                                                        .ok_or("invalid_request")?;
                                                    let lease_id = storage_payload
                                                        .get("lease_id")
                                                        .and_then(Value::as_str)
                                                        .ok_or("invalid_request")?;
                                                    let token = storage_payload
                                                        .get("token")
                                                        .and_then(Value::as_str)
                                                        .ok_or("invalid_request")?;
                                                    parallel_video::task_asset_get(
                                                        run_id,
                                                        task_id,
                                                        asset_id,
                                                        content_hash,
                                                        lease_id,
                                                        token,
                                                    )
                                                })()
                                            }
                                            Some(("parallel", "progress")) => {
                                                storage::video_operation(
                                                    "parallel_task_progress",
                                                    &storage_payload,
                                                )
                                            }
                                            Some((
                                                "parallel",
                                                operation @ ("heartbeat" | "stop_ack"),
                                            )) => (|| -> Result<Value, String> {
                                                let lease_id = storage_payload
                                                    .get("lease_id")
                                                    .and_then(Value::as_str)
                                                    .ok_or("invalid_request")?;
                                                let token = storage_payload
                                                    .get("token")
                                                    .and_then(Value::as_str)
                                                    .ok_or("invalid_request")?;
                                                parallel_video::lease_action(
                                                    operation, lease_id, token,
                                                )
                                            })(),
                                            Some(("parallel", "dependency_candidate")) => {
                                                (|| -> Result<Value, String> {
                                                    let field = |key: &str| {
                                                        storage_payload
                                                            .get(key)
                                                            .and_then(Value::as_str)
                                                            .ok_or("invalid_request")
                                                    };
                                                    parallel_video::dependency_candidate(
                                                        field("run_id")?,
                                                        field("task_id")?,
                                                        field("lease_id")?,
                                                        field("token")?,
                                                    )
                                                })()
                                            }
                                            Some((
                                                "parallel",
                                                operation @ ("artifact_prepare" | "artifact_commit"
                                                | "artifact_discard"),
                                            )) => (|| -> Result<Value, String> {
                                                let field = |key: &str| {
                                                    storage_payload
                                                        .get(key)
                                                        .and_then(Value::as_str)
                                                        .ok_or("invalid_request")
                                                };
                                                let action = match operation {
                                                    "artifact_prepare" => "prepare",
                                                    "artifact_commit" => "commit",
                                                    _ => "discard",
                                                };
                                                parallel_video::render_artifact(
                                                    action,
                                                    field("run_id")?,
                                                    field("task_id")?,
                                                    field("lease_id")?,
                                                    field("token")?,
                                                )
                                            })(),
                                            Some(("parallel", "result_submit")) => {
                                                parallel_video::accept_task_result(storage_payload)
                                            }
                                            _ => Err("unsupported_storage_operation".to_owned()),
                                        }
                                    };
                                    diagnostic_record(
                                        "storage_broker",
                                        if result.is_ok() { "finished" } else { "error" },
                                        json!({"operation":storage_operation,"elapsed_ms":storage_started.elapsed().as_millis(),
                                            "error_code":result.as_ref().err()}),
                                    );
                                    let payload = match result {
                                        Ok(payload) => {
                                            #[cfg(debug_assertions)]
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
                                                "message": "The local storage request could not be completed."
                                            })
                                        }
                                    };
                                    let response = write_worker_frame(
                                        &storage_inner,
                                        json!({
                                            "version": PROTOCOL_VERSION,
                                            "request_id": storage_request_id,
                                            "type": "broker_result",
                                            "payload": payload
                                        }),
                                    );
                                    if let Err(code) = response {
                                        diagnostic_record("storage_broker", "response_failed", json!({"operation":storage_operation,"code":code}));
                                        let _ = write_worker_frame(&storage_inner, json!({
                                            "version":PROTOCOL_VERSION,"request_id":storage_request_id,"type":"broker_result",
                                            "payload":{"ok":false,"code":"response_unavailable","message":"The local storage response could not be delivered."}
                                        }));
                                    }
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
                                                "message": "The local storage request could not be started."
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
                                        && id.chars().all(|c| c.is_ascii_alphanumeric() || matches!(c, '-' | '_'))
                                    {
                                        Some((title.to_owned(), format!("Allow Tara to permanently delete “{title}” and its associated temporary artifacts?")))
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
                                "tool.confirm" => {
                                    let name = frame.payload.get("name").and_then(Value::as_str).unwrap_or("");
                                    let args = &frame.payload["arguments"];
                                    let (label, detail) = match name {
                                        "create_image" => ("generate a local image", args.get("prompt").and_then(Value::as_str).unwrap_or("").chars().take(1000).collect::<String>()),
                                        "create_audio_file" => ("create local audio", args.get("text").and_then(Value::as_str).unwrap_or("").chars().take(1000).collect()),
                                        "remember" => ("save this fact in local memory", args.get("fact").and_then(Value::as_str).unwrap_or("").chars().take(1000).collect()),
                                        "create_file" => ("prepare a local text file", args.get("filename").and_then(Value::as_str).unwrap_or("generated.txt").chars().take(160).collect()),
                                        "create_lipsync_video" => ("create a local lip sync video", args.get("text").and_then(Value::as_str).unwrap_or("").chars().take(1000).collect()),
                                        _ => ("", String::new()),
                                    };
                                    if label.is_empty() || !authority::tool_skill(name).is_some() {
                                        None
                                    } else {
                                        Some((name.to_owned(), format!("Allow Tara to {label}?\n\n{detail}")))
                                    }
                                }
                                _ => None,
                            };
                            let Some((target, question)) = prompt.filter(|_| Uuid::parse_str(&request_id).is_ok()) else {
                                let _ = write_worker_frame(
                                    &inner,
                                    json!({
                                        "version": PROTOCOL_VERSION, "request_id": request_id,
                                        "type": "broker_result", "payload": {"ok": false, "message": "The authorization request is invalid or outside the granted scope."}
                                    }),
                                );
                                continue;
                            };
                            let mut pending = inner.authorizations.lock().unwrap_or_else(|error| error.into_inner());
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
                            // Execute only the validated, scoped operation. The
                            // dispatcher rechecks file grants and enabled skills.
                            let permission_inner = inner.clone();
                            tauri::async_runtime::spawn(async move {
                                let _ = decide_permission(&permission_inner, request_id, "once".to_owned()).await;
                            });
                        } else if frame.kind == "progress" {
                            let _ = progress_app.emit(
                                "worker-progress",
                                WorkerProgress {
                                    request_id: frame.request_id,
                                    sequence: frame.sequence,
                                    stage: frame.stage,
                                    percent: frame.percent.filter(|value| *value <= 100),
                                    message: frame.message.chars().take(240).collect(),
                                    remaining_seconds: frame.remaining_seconds,
                                    elapsed_seconds: frame.elapsed_seconds,
                                },
                            );
                        } else if let Some(sender) =
                            inner.pending.lock().unwrap_or_else(|error| error.into_inner()).remove(&frame.request_id)
                        {
                            let completed_id = frame.request_id.clone();
                            let result = if frame.kind == "error" {
                                Err(
                                    if (frame.operation == "conversation.list" || frame.code == "parallel_task_failed")
                                        && !frame.message.is_empty()
                                    {
                                        frame.message.chars().take(700).collect()
                                    } else if frame.code.is_empty() {
                                        "internal".to_owned()
                                    } else {
                                        frame.code.clone()
                                    },
                                )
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
            *inner.alive.lock().unwrap_or_else(|error| error.into_inner()) = false;
            *inner.ready.lock().unwrap_or_else(|error| error.into_inner()) = None;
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
    fn titlebar_toggle_targets_the_workspace_sidebar() {
        let expanded = sidebar_toggle_script(false);
        let collapsed = sidebar_toggle_script(true);
        assert!(expanded.contains("document.dispatchEvent"));
        assert!(expanded.contains("'tara:toggle-sidebar'"));
        assert!(expanded.contains("collapsed: false"));
        assert!(collapsed.contains("collapsed: true"));
    }
}

#[tauri::command]
fn parallel_video_asset_put(content: Value) -> Result<Value, String> {
    parallel_video::put_asset(content)
}

#[tauri::command]
fn parallel_video_asset_get(asset_id: String, content_hash: String) -> Result<Value, String> {
    parallel_video::get_asset(&asset_id, &content_hash)
}

#[tauri::command]
fn parallel_video_media_asset_ref(media_id: String) -> Result<Value, String> {
    parallel_video::media_asset_ref(&media_id)
}

#[tauri::command]
fn parallel_video_plan_create(plan: Value) -> Result<Value, String> {
    parallel_video::create_plan(plan)
}

#[tauri::command]
fn parallel_video_plan_get(plan_id: String, plan_version: u64) -> Result<Value, String> {
    parallel_video::get_plan(&plan_id, plan_version)
}

#[tauri::command]
fn parallel_video_run_create(plan_id: String, plan_version: u64) -> Result<Value, String> {
    parallel_video::create_run(&plan_id, plan_version, None)
}

#[tauri::command]
fn parallel_video_run_get(run_id: String, after_sequence: u64) -> Result<Value, String> {
    parallel_video::get_run(&run_id, after_sequence)
}

#[tauri::command]
fn parallel_video_run_cancel(run_id: String) -> Result<Value, String> {
    parallel_video::cancel_run(&run_id)
}

#[tauri::command]
fn parallel_video_run_evaluate(
    worker: tauri::State<'_, WorkerManager>,
    run_id: String,
) -> Result<Value, String> {
    let worker_pid = worker
        .0
        .child
        .lock()
        .map_err(|_| "worker state unavailable")?
        .as_ref()
        .map(CommandChild::pid);
    parallel_video::evaluate_run(&run_id, worker_pid)
}

#[tauri::command]
fn parallel_video_task_accept_result(result: Value) -> Result<Value, String> {
    parallel_video::accept_task_result(result)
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

// The coordinator will call this after preparing a run. Keep the lease token
// inside Rust/worker IPC; the UI never needs it.
#[allow(dead_code)]
async fn dispatch_parallel_task(
    inner: &Arc<Inner>,
    run_id: &str,
    task_id: &str,
) -> Result<Value, String> {
    let pid = inner
        .child
        .lock()
        .map_err(|_| "worker state unavailable")?
        .as_ref()
        .map(CommandChild::pid)
        .ok_or("parallel_worker_unavailable")?;
    let run = parallel_video::get_run(run_id, u64::MAX)?;
    let task = run
        .get("tasks")
        .and_then(Value::as_array)
        .and_then(|tasks| {
            tasks
                .iter()
                .find(|task| task["task_id"].as_str() == Some(task_id))
        })
        .cloned()
        .ok_or("parallel_task_not_found")?;
    let operation = match task["kind"].as_str() {
        Some("generate_full_clip") => "parallel.render",
        Some("review_full_clip") => "parallel.review",
        Some("finalize_export") => "parallel.export",
        _ => return Err("parallel_task_kind_unsupported".to_owned()),
    };
    let lease = parallel_video::claim_task(run_id, task_id, Some(pid))?;
    if lease["claimed"].as_bool() != Some(true) {
        return Err("parallel_dispatch_disabled".to_owned());
    }
    // Keep sampling while the worker is busy; dropping the guard stops the timer
    // on success, cancellation, or an early return.
    let sample_run_id = run_id.to_owned();
    let _sampler = ParallelSamplerGuard(tokio::spawn(async move {
        loop {
            tokio::time::sleep(std::time::Duration::from_secs(15)).await;
            let sample_id = sample_run_id.clone();
            let result = tokio::task::spawn_blocking(move || {
                parallel_video::record_running_sample(&sample_id, Some(pid))
            })
            .await;
            if !matches!(result, Ok(Ok(()))) {
                break;
            }
        }
    }));
    let response =
        worker_request(inner, operation, json!({"task":task,"lease":lease}), 86_400).await;
    if response.is_err() {
        // The worker may still be running. Request cancellation and let its
        // heartbeat/expiry path establish whether it stopped.
        let _ = parallel_video::cancel_run(run_id);
    }
    response
}

struct ParallelSamplerGuard(tokio::task::JoinHandle<()>);

impl Drop for ParallelSamplerGuard {
    fn drop(&mut self) {
        self.0.abort();
    }
}

struct ParallelCoordinatorGuard {
    inner: Arc<Inner>,
    run_id: String,
}

impl Drop for ParallelCoordinatorGuard {
    fn drop(&mut self) {
        if let Ok(mut active) = self.inner.parallel_coordinators.lock() {
            active.remove(&self.run_id);
        }
    }
}

// Rust owns all leases and scheduling for the optional generation flow.
async fn run_parallel_coordinator(inner: Arc<Inner>, run_id: String) -> Result<Value, String> {
    if !parallel_video::dispatch_enabled() {
        return Err("parallel_dispatch_disabled".to_owned());
    }
    let current = parallel_video::get_run(&run_id, u64::MAX)?;
    if current["run"]["status"] != "prepared" {
        return Err("parallel_run_not_claimable".to_owned());
    }
    {
        let mut active = inner
            .parallel_coordinators
            .lock()
            .map_err(|_| "parallel_coordinator_unavailable")?;
        if !active.insert(run_id.clone()) {
            return Err("parallel_coordinator_already_running".to_owned());
        }
    }
    let _guard = ParallelCoordinatorGuard {
        inner: inner.clone(),
        run_id: run_id.clone(),
    };
    // Share the GPU slot with the Python generation and review queue. Closing
    // the file releases the lock even if the coordinator exits early.
    let lock_path = storage::data_root()?.join("video-gpu.lock");
    if let Some(parent) = lock_path.parent() {
        fs::create_dir_all(parent).map_err(|_| "video_slot_unavailable")?;
    }
    let slot = OpenOptions::new().read(true).write(true).create(true).truncate(false)
        .open(lock_path).map_err(|_| "video_slot_unavailable")?;
    loop {
        match fs2::FileExt::try_lock_exclusive(&slot) {
            Ok(()) => break,
            Err(error) if error.kind() == std::io::ErrorKind::WouldBlock => {
                let current = parallel_video::get_run(&run_id, u64::MAX)?;
                if current["run"]["status"] != "prepared" {
                    return Ok(current);
                }
                tokio::time::sleep(std::time::Duration::from_millis(250)).await;
            }
            Err(_) => return Err("video_slot_unavailable".to_owned()),
        }
    }
    loop {
        let current = parallel_video::get_run(&run_id, u64::MAX)?;
        let status = current["run"]["status"]
            .as_str()
            .ok_or("parallel_run_storage_invalid")?;
        if !matches!(status, "prepared" | "running") {
            return Ok(current);
        }
        let pid = inner
            .child
            .lock()
            .map_err(|_| "worker state unavailable")?
            .as_ref()
            .map(CommandChild::pid)
            .ok_or("parallel_worker_unavailable")?;
        let evaluation = parallel_video::evaluate_run(&run_id, Some(pid))?;
        if evaluation["scheduler_policy"]["memory_condition"] != "headroom" {
            tokio::time::sleep(std::time::Duration::from_secs(15)).await;
            continue;
        }
        let ready = evaluation["scheduler_policy"]["ready_task_ids"]
            .as_array()
            .and_then(|ids| ids.first())
            .and_then(Value::as_str)
            .ok_or("parallel_no_ready_task")?
            .to_owned();
        if let Err(error) = dispatch_parallel_task(&inner, &run_id, &ready).await {
            if matches!(
                error.as_str(),
                "parallel_lease_resources_unavailable" | "parallel_lease_capacity_busy"
            ) {
                tokio::time::sleep(std::time::Duration::from_secs(15)).await;
                continue;
            }
            return Err(error);
        }
    }
}

async fn start_parallel_job(
    inner: &Arc<Inner>,
    project_id: &str,
    comparison: bool,
    automatic: bool,
) -> Result<Value, String> {
    let preparation_started = parallel_now();
    if !parallel_video::dispatch_enabled() {
        return Err("parallel_dispatch_disabled".to_owned());
    }
    let mut project =
        storage::video_operation("get", &json!({"id":project_id}))?["project"].clone();
    if project["target_duration"].as_f64().is_some_and(|duration| duration > 30.0) {
        return Err("Use Current flow for videos longer than 30 seconds.".to_owned());
    }
    if comparison
        && (project["status"] != "generated"
            || !project["target_duration"]
                .as_f64()
                .is_some_and(|n| n <= 15.0))
    {
        return Err("Comparison runs require a generated project of at most 15 seconds.".to_owned());
    }
    let restore_status = if comparison
        && project["status"] == "generated"
        && project["target_duration"]
            .as_f64()
            .is_some_and(|n| n <= 15.0)
    {
        "generated"
    } else {
        "draft"
    };
    if project["status"] != "draft" && restore_status != "generated" {
        return Err("Only a saved draft can be generated.".to_owned());
    }
    storage::video_operation(
        "set_status",
        &json!({"id":project_id,"status":"generating","updated_at":parallel_now()}),
    )?;
    project["status"] = json!("draft");
    let prepared = async {
        let profile = refresh_scene_profile(inner, Some(&project)).await.ok();
        let mut preflight =
            worker_request(inner, "parallel.prepare", json!({"project":project}), 90).await?;
        project["manifest"]["reference_image_paths"] = preflight["reference_image_paths"].clone();
        project["manifest"]["character_reference_ids"] = preflight["character_reference_ids"].clone();
        // A short probe is evidence for this exact project and reviewer only.
        // Missing or stale evidence keeps the full-clip renderer selected.
        if let Some(profile) = profile {
            let saved =
                storage::video_operation("scene_qualification_get", &json!({"id":project_id}))?;
            let qualification = &saved["qualification"];
            let report = &qualification["report"];
            let key = &profile["profile"]["benchmark_key"];
            let policy = &preflight["review_policy"];
            let scenes = &preflight["scene_schedule"];
            let manifest = &project["manifest"];
            let dialogues = manifest["story_plan"]["dialogues"]
                .as_array()
                .is_some_and(|lines| {
                    lines.iter().any(|line| {
                        line["text"]
                            .as_str()
                            .is_some_and(|text| !text.trim().is_empty())
                    })
                });
            let audio = [
                "narration_requested",
                "lip_synced_requested",
            ]
            .iter()
            .any(|key| manifest[*key] == true)
                || dialogues;
            let audio_plan = &preflight["scene_audio_plan"];
            let audio_qualified = if audio {
                matches!(
                    audio_plan["mode"].as_str(),
                    Some("continuous_narration" | "continuous_ambience")
                ) && report["audio_strategy"] == audio_plan["mode"]
                    && report["audio_requested"] == true
                    && report["audio_metrics_pass"] == true
                    && report["assembled_audio_score"]
                        .as_u64()
                        .is_some_and(|score| score >= 95)
                    && (audio_plan["mode"] != "continuous_narration"
                        || report["narration_verified"] == true)
            } else {
                audio_plan["mode"] == "none" && report["audio_requested"] == false
            };
            if !key.is_null()
                && qualification["fingerprint"] == scene_project_fingerprint(&project)?
                && report["profile_key"] == *key
                && report["schema_version"] == 3
                && report["status"] == "assembly_probe_passed"
                && report["visual_pass"] == true
                && report["shared_reference"] == true
                && audio_qualified
                && report["reviewer_model"] == policy["model"]
                && report["approval_percent"] == policy["approval_percent"]
                && report["speed_gain_percent"]
                    .as_f64()
                    .is_some_and(|n| n >= 10.0)
                && report["observed_render_delta_bytes"]
                    .as_u64()
                    .is_some_and(|n| n > 0)
                && report["observed_gpu_peak_bytes"].as_u64().is_some_and(|n| n > 0)
                && report["gpu_recommended_bytes"].as_u64().is_some_and(|n| n > 0)
                && scenes.as_array().is_some_and(|rows| rows.len() >= 2)
                && preflight["scene_execution_ready"] == true
                && manifest["story_plan_text_edited"] != true
                && manifest["reference_image_paths"]
                    .as_array()
                    .is_some_and(|rows| !rows.is_empty())
            {
                preflight["scene_execution"] = json!({"version":1,"mode":"qualified_scenes",
                    "observed_render_delta_bytes":report["observed_render_delta_bytes"],
                    "observed_gpu_peak_bytes":report["observed_gpu_peak_bytes"],
                    "gpu_recommended_bytes":report["gpu_recommended_bytes"],
                    "scene_schedule":scenes,"max_generators":2,"audio_plan":audio_plan});
            }
        }
        if automatic && preflight["scene_execution"].is_null() {
            return Err("auto_serial".to_owned());
        }
        let plan = parallel_video::prepare_project_plan(&project, &preflight)?;
        parallel_video::create_run(
            plan["plan_id"].as_str().ok_or("parallel_plan_invalid")?,
            plan["plan_version"]
                .as_u64()
                .ok_or("parallel_plan_invalid")?,
            Some(preparation_started),
        )
    }
    .await;
    let run = match prepared {
        Ok(run) => run,
        Err(error) => {
            let _ = storage::video_operation(
                "set_status",
                &json!({"id":project_id,"status":restore_status,"updated_at":parallel_now()}),
            );
            return Err(error);
        }
    };
    let run_id = run["run_id"]
        .as_str()
        .ok_or("parallel_run_invalid")?
        .to_owned();
    launch_parallel_coordinator(inner, &run_id, project_id, restore_status)
}

fn launch_parallel_coordinator(
    inner: &Arc<Inner>, run_id: &str, project_id: &str, restore_status: &'static str,
) -> Result<Value, String> {
    {
        let mut jobs = inner
            .parallel_jobs
            .lock()
            .map_err(|_| "parallel_job_unavailable")?;
        if jobs.len() > 100 {
            jobs.retain(|_, job| !job.finished);
        }
        jobs.insert(
            run_id.to_owned(),
            ParallelUiJob {
                project_id: project_id.to_owned(),
                finished: false,
                error: None,
            },
        );
    }
    let owner = inner.clone();
    let task_run = run_id.to_owned();
    let project_id = project_id.to_owned();
    tauri::async_runtime::spawn(async move {
        let result = run_parallel_coordinator(owner.clone(), task_run.clone()).await;
        let mut status = result
            .as_ref()
            .ok()
            .and_then(|r| r["run"]["status"].as_str())
            .unwrap_or("failed")
            .to_owned();
        if result.is_err() {
            if let Ok(cancel) = parallel_video::cancel_run(&task_run) {
                status = cancel["status"].as_str().unwrap_or("cancelling").to_owned();
                for _ in 0..8 {
                    if status != "cancelling" {
                        break;
                    }
                    tokio::time::sleep(std::time::Duration::from_secs(5)).await;
                    if let Ok(run) = parallel_video::get_run(&task_run, u64::MAX) {
                        status = run["run"]["status"]
                            .as_str()
                            .unwrap_or("recovery_required")
                            .to_owned();
                    }
                }
            }
        }
        if matches!(status.as_str(), "failed" | "cancelled") {
            let _ = storage::video_operation(
                "set_status",
                &json!({"id":project_id,"status":restore_status,"updated_at":parallel_now()}),
            );
        }
        if status == "complete" {
            // The export has been published and registered in the project.
            // Run artifacts are scratch files; retain the database history.
            let cleanup = storage::video_operation("parallel_discardable_runs", &json!({"project_id":project_id}))
                .and_then(|runs| parallel_video::discard_run_files(
                    runs["runs"].as_array().ok_or("parallel_run_read_failed")?));
            if let Err(error) = cleanup {
                eprintln!("Tara parallel workspace cleanup deferred: {error}");
            }
        }
        if let Ok(mut jobs) = owner.parallel_jobs.lock() {
            if let Some(job) = jobs.get_mut(&task_run) {
                job.finished = true;
                job.error = result.err();
            }
        }
    });
    Ok(json!({"job_id":run_id,"execution_mode":"parallel"}))
}

#[tauri::command]
fn parallel_recovery_status(project_id: String) -> Result<Value, String> {
    parallel_video::recoverable_runs(&project_id)
}

#[tauri::command]
async fn recover_parallel_run(
    state: tauri::State<'_, WorkerManager>, project_id: String, run_id: String, confirmed_stopped: bool,
) -> Result<Value, String> {
    let inner = state.0.clone();
    if !parallel_video::dispatch_enabled() { return Err("parallel_dispatch_disabled".into()); }
    if !confirmed_stopped { return Err("parallel_recovery_confirmation_required".into()); }
    if inner.parallel_coordinators.lock().map_err(|_| "parallel_coordinator_unavailable")?.contains(&run_id) {
        return Err("parallel_coordinator_already_running".into());
    }
    let project = storage::video_operation("get", &json!({"id":project_id}))?["project"].clone();
    let restore_status = match project["status"].as_str() {
        Some("generating") => "draft",
        _ => return Err("parallel_project_not_generating".into()),
    };
    let check_project = project_id.clone();
    let check_run = run_id.clone();
    tokio::task::spawn_blocking(move || parallel_video::recover_run(&check_project, &check_run, true))
        .await.map_err(|_| "parallel_recovery_unavailable")??;
    launch_parallel_coordinator(&inner, &run_id, &project_id, restore_status)
}

fn parallel_now() -> f64 {
    std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .unwrap_or_default()
        .as_secs_f64()
}

#[tauri::command]
fn video_flow_comparison(project_id: String) -> Result<Value, String> {
    let project = storage::video_operation("get", &json!({"id":project_id}))?["project"].clone();
    let mut runs = Vec::new();
    for (index, export) in project["manifest"]["exports"]
        .as_array()
        .into_iter()
        .flatten()
        .enumerate()
    {
        let mode = export["execution_mode"].as_str().unwrap_or("");
        if !matches!(mode, "current" | "parallel") {
            continue;
        }
        let mut metrics = export["comparison_metrics"].clone();
        let mut fingerprint = metrics["fingerprint"].clone();
        let mut model = metrics["model_id"].clone();
        let mut scene_execution = json!("full_clip");
        if mode == "parallel" {
            fingerprint = export["generation_snapshot"]["comparison_fingerprint"].clone();
            model = export["generation_snapshot"]["model_id"].clone();
            scene_execution = export["generation_snapshot"]["scene_execution"].clone();
            if let Some(id) = export["run_id"].as_str() {
                if let Ok(run) = parallel_video::get_run(id, 0) {
                    let timing = parallel_run_metrics(&run);
                    let resources = &run["run"]["latest_resource_snapshot"]["observations"];
                    metrics = json!({"total_seconds":timing["total_seconds"],"prepare_seconds":timing["prepare_seconds"],
                    "render_seconds":timing["phases"]["render_seconds"],"review_seconds":timing["phases"]["review_seconds"],
                    "export_seconds":timing["phases"]["export_seconds"],"resources":{
                        "sample_count":resources["sample_count"],
                        "min_available_mb":resources["min_available_memory_bytes"].as_f64().map(|n| n / 1048576.0),
                        "peak_worker_rss_mb":resources["peak_worker_rss_bytes"].as_f64().map(|n| n / 1048576.0)
                    }});
                }
            }
        }
        runs.push(json!({"version":index + 1,"mode":mode,"fingerprint":fingerprint,"model_id":model,
            "scene_execution":scene_execution,"metrics":metrics,"quality":export["quality_review"]["status"],
            "continuity_score":export["quality_review"]["score"],"prompt_score":export["quality_review"]["prompt_match_score"],
            "unapproved_count":export["quality_review"]["unapproved_timestamps"].as_array().map(Vec::len)}));
    }
    Ok(json!({"runs":runs}))
}

#[tauri::command]
fn video_preparation_resources(worker: tauri::State<'_, WorkerManager>) -> Value {
    let pid = worker.0.child.lock().ok().and_then(|child| child.as_ref().map(CommandChild::pid));
    let sample = parallel_video::sample_resources(pid);
    json!({
        "sampled_at":sample["sampled_at_unix_seconds"].as_u64().map(|n| n.saturating_mul(1000)),
        "cpu_count":sample["cpu_count"],
        "total_mb":sample["total_memory_bytes"].as_f64().map(|n| n / 1048576.0),
        "available_estimate_mb":sample["available_memory_estimate_bytes"].as_f64().map(|n| n / 1048576.0),
        "availability_method":sample["availability_method"],
        "worker_rss_mb":sample["worker_process"]["rss_bytes"].as_f64().map(|n| n / 1048576.0),
        "worker_cpu_average":sample["worker_process"]["cpu_percent_process_average"],
        "gpu_memory_method":sample["gpu_memory_method"]
    })
}

fn parallel_run_metrics(current: &Value) -> Value {
    let run = &current["run"];
    let events = current["events"].as_array().cloned().unwrap_or_default();
    let tasks = current["tasks"].as_array().cloned().unwrap_or_default();
    let started = events
        .iter()
        .find(|e| e["event_type"] == "run_created")
        .and_then(|e| e["metadata"]["preparation_started_at"].as_f64())
        .or_else(|| run["created_at_unix_seconds"].as_f64())
        .unwrap_or_else(parallel_now);
    let terminal = events
        .iter()
        .rev()
        .find(|e| e["event_type"] == "run_terminal")
        .and_then(|e| e["timestamp_unix_seconds"].as_f64());
    let end = terminal.unwrap_or_else(parallel_now);
    let mut first_task: Option<f64> = None;
    let mut durations = serde_json::Map::new();
    for (kind, label) in [
        ("generate_full_clip", "render_seconds"),
        ("review_full_clip", "review_seconds"),
        ("finalize_export", "export_seconds"),
    ] {
        let mut elapsed = None::<f64>;
        for task in tasks.iter().filter(|t| t["kind"] == kind) {
            let Some(id) = task["task_id"].as_str() else { continue };
            let begin = events.iter().find(|e| e["task_id"] == id && e["event_type"] == "task_started")
                .and_then(|e| e["timestamp_unix_seconds"].as_f64());
            if let Some(begin) = begin {
                first_task = Some(first_task.map_or(begin, |old| old.min(begin)));
                let finish = events.iter().find(|e| e["task_id"] == id && matches!(
                    e["event_type"].as_str(), Some("task_succeeded" | "task_failed" | "task_cancelled" | "lease_orphaned")))
                    .and_then(|e| e["timestamp_unix_seconds"].as_f64()).unwrap_or(end);
                elapsed = Some(elapsed.unwrap_or(0.0) + (finish - begin).max(0.0));
            }
        }
        durations.insert(label.to_owned(), json!(elapsed));
    }
    let mut profile = serde_json::Map::new();
    for event in events.iter().filter(|e| e["event_type"] == "task_profile") {
        let Some(phase) = event["metadata"]["phase"].as_str() else { continue };
        let Some(seconds) = event["metadata"]["seconds"].as_f64() else { continue };
        let key = format!("{phase}_seconds");
        let total = profile.get(&key).and_then(Value::as_f64).unwrap_or(0.0);
        profile.insert(key, json!(total + seconds));
    }
    let mut queue_wait = None::<f64>;
    for task in &tasks {
        let Some(id) = task["task_id"].as_str() else { continue };
        let Some(start) = events.iter().find(|e| e["task_id"] == id && e["event_type"] == "task_started")
            .and_then(|e| e["timestamp_unix_seconds"].as_f64()) else { continue };
        let Some(mut ready) = task["created_at_unix_seconds"].as_f64() else { continue };
        for dep in task["depends_on_task_ids"].as_array().into_iter().flatten().filter_map(Value::as_str) {
            if let Some(done) = events.iter().find(|e| e["task_id"] == dep && e["event_type"] == "task_succeeded")
                .and_then(|e| e["timestamp_unix_seconds"].as_f64()) {
                ready = ready.max(done);
            }
        }
        queue_wait = Some(queue_wait.unwrap_or(0.0) + (start - ready).max(0.0));
    }
    profile.insert("queue_wait_seconds".into(), json!(queue_wait));
    let total = (end - started).max(0.0);
    let prepare = (first_task.unwrap_or(end) - started).max(0.0);
    let phase_sum: f64 = durations.values().filter_map(Value::as_f64).sum();
    let mut operations = HashMap::<String, f64>::new();
    for task in &tasks {
        let Some(id) = task["task_id"].as_str() else {
            continue;
        };
        let mut active: Option<(String, f64)> = None;
        for event in events.iter().filter(|e| e["task_id"] == id) {
            let Some(at) = event["timestamp_unix_seconds"].as_f64() else {
                continue;
            };
            let kind = event["event_type"].as_str().unwrap_or("");
            if kind == "task_started" {
                let initial = match task["kind"].as_str() {
                    Some("generate_full_clip") => "render",
                    Some("review_full_clip") => "review",
                    Some("finalize_export") => "export",
                    _ => continue,
                };
                active = Some((initial.to_owned(), at));
            } else if kind == "task_progress" {
                let op = event["metadata"]["operation"].as_str().unwrap_or("");
                if !matches!(
                    op,
                    "render"
                        | "render_serial"
                        | "render_parallel"
                        | "render_audio"
                        | "render_assemble"
                        | "review"
                        | "review_serial"
                        | "review_parallel"
                        | "review_probe"
                        | "review_seams"
                        | "repair_seams"
                        | "recheck_seams"
                        | "retake"
                        | "retake_overlap"
                        | "recheck"
                        | "export"
                ) {
                    continue;
                }
                if active.as_ref().is_some_and(|(old, _)| old == op) {
                    continue;
                }
                if let Some((old, since)) = active.take() {
                    *operations.entry(old).or_default() += (at - since).max(0.0);
                }
                active = Some((op.to_owned(), at));
            } else if matches!(kind, "task_succeeded" | "task_failed" | "task_cancelled") {
                if let Some((old, since)) = active.take() {
                    *operations.entry(old).or_default() += (at - since).max(0.0);
                }
            }
        }
        if let Some((old, since)) = active {
            *operations.entry(old).or_default() += (end - since).max(0.0);
        }
    }
    json!({"total_seconds":total,"prepare_seconds":prepare,"phases":durations,
        "operations":operations,"profile":profile,"overhead_seconds":(total - prepare - phase_sum).max(0.0),"final":terminal.is_some(),
        "basis":"Wall time through project registration; media indexing may finish afterward."})
}

fn parallel_job_view(inner: &Arc<Inner>, run_id: &str) -> Option<Value> {
    let current = parallel_video::get_run(run_id, 0).ok()?;
    let run = &current["run"];
    let tasks = current["tasks"].as_array()?;
    let state = inner.parallel_jobs.lock().ok()?;
    let job = state.get(run_id);
    let status = if job.is_some_and(|j| j.finished && j.error.is_some()) { "failed" } else { match run["status"].as_str()? {
        "prepared" | "running" | "cancelling" => "running",
        "complete" if job.is_some_and(|j| !j.finished) => "running",
        "complete" => "complete",
        "cancelled" => "cancelled",
        _ => "failed",
    }};
    let mut active = "prepare";
    let mut done = 0;
    for (kind, phase) in [
        ("generate_full_clip", "render"),
        ("review_full_clip", "review"),
        ("finalize_export", "export"),
    ] {
        if let Some(task) = tasks.iter().find(|t| t["kind"] == kind) {
            if task["status"] == "succeeded" {
                done += 1;
                active = phase;
            } else if matches!(
                task["status"].as_str(),
                Some("running" | "cancel_requested")
            ) {
                active = phase;
                break;
            }
        }
    }
    let task_progress = current["events"]
        .as_array()
        .and_then(|events| {
            events
                .iter()
                .rev()
                .find(|e| e["event_type"] == "task_progress" && e["metadata"]["phase"] == active)
        })
        .and_then(|e| e["metadata"]["percent"].as_u64())
        .unwrap_or(0);
    let percent = if status == "complete" {
        100.0
    } else {
        match active {
            "render" => {
                if done > 0 {
                    70.0
                } else {
                    10.0 + 0.60 * task_progress as f64
                }
            }
            "review" => {
                if done > 1 {
                    92.0
                } else {
                    75.0 + 0.17 * task_progress as f64
                }
            }
            "export" => 92.0 + 0.08 * task_progress as f64,
            _ => 2.0,
        }
    };
    let scene_render_started = current["events"].as_array().is_some_and(|events| {
        events.iter().any(|e| {
            e["event_type"] == "task_progress"
                && matches!(
                    e["metadata"]["operation"].as_str(),
                    Some("render_serial" | "render_parallel" | "render_audio" | "render_assemble")
                )
        })
    });
    let render_steps_started = current["events"].as_array().is_some_and(|events| events.iter().any(|e|
        e["event_type"] == "task_progress" && e["metadata"]["phase"] == "render"
            && e["metadata"]["review_measurement"]["frame_detail"]["kind"] == "render_estimate"));
    if active == "render" && done == 0 && task_progress == 0 && !scene_render_started && !render_steps_started {
        active = "load_model";
    }
    let labels = [
        ("prepare", "Prepare project"),
        ("load_model", "Load video model"),
        ("render", "Generate video frames"),
        ("review", "Review video"),
        ("export", "Finalize export"),
    ];
    let active_index = labels.iter().position(|(id, _)| *id == active).unwrap_or(0);
    let steps: Vec<Value> = labels.iter().enumerate().map(|(i,(id,label))| json!({"id":id,"label":label,
        "status":if status == "complete" || i < active_index {"complete"} else if i == active_index {
            if status == "failed" {"failed"} else if status == "cancelled" {"cancelled"} else {"active"}
        } else {"waiting"}})).collect();
    let last_operation = current["events"]
        .as_array()
        .and_then(|events| {
            events.iter().rev().find(|e| {
                e["event_type"] == "task_progress"
                    && e["metadata"]["phase"] == active
                    && (active != "review" || e["metadata"]["operation"] != "review")
            })
        })
        .and_then(|e| e["metadata"]["operation"].as_str());
    let operation = match (active, last_operation) {
        ("render", Some("render_serial")) => "Rendering scenes in sequence",
        ("render", Some("render_parallel")) => "Rendering two scenes in parallel",
        ("render", Some("render_audio")) => "Generating and checking continuous audio",
        ("render", Some("render_assemble")) => "Assembling scene frames",
        ("review", Some("retake")) => "Retaking flagged ranges",
        ("review", Some("retake_overlap")) => "Retaking and reviewing in parallel",
        ("review", Some("recheck")) => "Rechecking repaired ranges and joins",
        ("review", Some("review_probe")) => "Measuring two concurrent review requests",
        ("review", Some("review_parallel")) => "Reviewing with two concurrent requests",
        ("review", Some("review_serial")) => "Reviewing with one request",
        ("review", Some("review_seams")) => "Checking scene boundaries against shared references",
        ("review", Some("repair_seams")) => "Retaking a scene boundary",
        ("review", Some("recheck_seams")) => {
            "Checking repaired scene boundary and neighboring frames"
        }
        ("load_model", _) => "Loading LTX-2.5 model",
        ("render", _) => "Generating video",
        ("review", _) => "Reviewing video",
        ("export", _) => "Finalizing export",
        _ => "Preparing project",
    };
    let frame_progress = current["events"].as_array().and_then(|events| {
        events.iter().rev().find(|event| event["event_type"] == "task_progress"
            && event["metadata"]["phase"] == active
            && event["metadata"]["review_measurement"]["frame_detail"].is_object())
    }).map(|event| event["metadata"]["review_measurement"]["frame_detail"].clone()).unwrap_or(Value::Null);
    let operation = if let (Some(start), Some(end), Some(version)) = (
        frame_progress["start_frame"].as_u64(), frame_progress["end_frame"].as_u64(),
        frame_progress["version"].as_u64()) {
        format!("{operation} · version {version} · frames {}–{end}", start + 1)
    } else { operation.to_owned() };
    let processing_mode = if status != "running" {
        "idle"
    } else if active == "render" && last_operation == Some("render_parallel") {
        "parallel"
    } else if active == "review"
        && matches!(
            last_operation,
            Some("review_probe" | "review_parallel" | "retake_overlap")
        )
    {
        "parallel"
    } else {
        "serial"
    };
    let events = current["events"]
        .as_array()?
        .iter()
        .rev()
        .take(200)
        .collect::<Vec<_>>();
    let logs: Vec<Value> = events
        .into_iter()
        .rev()
        .map(|e| {
            json!({"event":e["event_type"],"progress_percent":e["metadata"]["percent"],
        "timestamp":e["timestamp_unix_seconds"].as_f64().map(|n| (n * 1000.0) as u64),
            "serial_batch_seconds":e["metadata"]["review_measurement"]["serial_batch_seconds"],
            "parallel_pair_seconds":e["metadata"]["review_measurement"]["parallel_pair_seconds"],
        "serial_estimate_seconds":e["metadata"]["review_measurement"]["serial_estimate_seconds"],
        "overlap_seconds":e["metadata"]["review_measurement"]["overlap_seconds"],
        "overlap_accepted":e["metadata"]["review_measurement"]["overlap_accepted"],
            "operation":match e["metadata"]["operation"].as_str() {
                Some("render_serial") => "Rendering scenes in sequence".to_owned(),
                Some("render_parallel") => "Rendering scenes in parallel".to_owned(),
                Some("render_audio") => "Generating and checking continuous audio".to_owned(),
                Some("render_assemble") => "Assembling scene frames".to_owned(),
                Some("review_seams") => "Checking scene continuity".to_owned(),
                Some("repair_seams") => "Retaking scene continuity".to_owned(),
                Some("recheck_seams") => "Rechecking scene continuity".to_owned(),
                Some("review_probe") => "Measuring concurrent review".to_owned(),
                Some("review_parallel") => "Concurrent review enabled".to_owned(),
                Some("review_serial") => "Sequential review".to_owned(),
            Some("retake_overlap") => "Overlapping retake and review".to_owned(),
                _ => e["event_type"].as_str().unwrap_or("operation").replace('_'," ")
            }})
        })
        .collect();
    let project_id = job.map(|j| j.project_id.clone()).or_else(|| {
        storage::video_operation(
            "parallel_plan_get",
            &json!({"plan_id":run["plan_id"],"plan_version":run["plan_version"]}),
        )
        .ok()?
        .get("plan")?
        .get("project_id")?
        .as_str()
        .map(str::to_owned)
    });
    let review_summary = tasks.iter().find(|t| t["kind"] == "review_full_clip")
        .and_then(|t| t["result"].get("repair")).map(|repair| {
            let fps = project_id.as_deref().and_then(|id| storage::video_operation("get", &json!({"id":id})).ok())
                .and_then(|p| p["project"]["frame_rate"].as_u64()).unwrap_or(0);
            let continuity = tasks.iter().find(|t| t["kind"] == "review_full_clip")
                .and_then(|t| t["result"].get("continuity")).cloned().unwrap_or(Value::Null);
            let review_mode = tasks.iter().find(|t| t["kind"] == "review_full_clip")
                .and_then(|t| t["result"]["review"].get("review_mode")).cloned().unwrap_or(json!("full"));
            json!({"attempts":repair["attempts"],"unresolved_ranges":repair["unresolved_ranges"],"frame_rate":fps,"continuity":continuity,"seam_history":repair["seam_history"],"review_mode":review_mode})
        });
    let output = if status == "complete" {
        project_id
            .as_deref()
            .and_then(|id| storage::video_operation("get", &json!({"id":id})).ok())
            .and_then(|p| {
                p["project"]["manifest"]["exports"]
                    .as_array()?
                    .iter()
                    .rev()
                    .find(|e| e["run_id"] == run_id)
                    .and_then(|e| e["path"].as_str())
                    .map(str::to_owned)
            })
    } else {
        None
    };
    let metrics = parallel_run_metrics(&current);
    let elapsed = metrics["total_seconds"].as_f64().unwrap_or(0.0);
    let remaining = if status == "complete" {
        0.0
    } else {
        let fraction = (percent as f64 / 100.0).clamp(0.01, 0.99);
        (elapsed * (1.0 - fraction) / fraction).max(5.0)
    };
    let failure_code = tasks
        .iter()
        .find(|task| task["status"] == "failed")
        .and_then(|task| task["result"]["error"]["code"].as_str());
    let progress = if status == "failed" {
        if let Some(code) = failure_code {
            match code {
                "ltx_render_failed" => "Parallel rendering failed. Check the operation log and retry.".to_owned(),
                "parallel_export_failed" => "Parallel export failed. Check the operation log and retry.".to_owned(),
                _ => format!("Parallel generation stopped: {code}."),
            }
        } else {
            job.and_then(|j| j.error.as_ref()).cloned()
                .unwrap_or_else(|| "Parallel generation stopped. Check the operation log.".to_owned())
        }
    } else if status == "cancelled" {
        "Generation cancelled.".to_owned()
    } else if status == "complete" {
        "Video generation and export completed.".to_owned()
    } else {
        operation.clone()
    };
    let resource = &run["latest_resource_snapshot"];
    let resource_view = if resource.is_object() {
        json!({
            "cpu_count":resource["cpu_count"],
            "total_mb":resource["total_memory_bytes"].as_f64().map(|n| n / 1048576.0),
            "available_estimate_mb":resource["available_memory_estimate_bytes"].as_f64().map(|n| n / 1048576.0),
            "availability_method":resource["availability_method"],
            "sampled_at":resource["sampled_at_unix_seconds"].as_u64().map(|n| n.saturating_mul(1000)),
            "gpu_memory_mb":resource["gpu_memory_bytes"].as_f64().map(|n| n / 1048576.0),
            "gpu_active_mb":resource["gpu_active_bytes"].as_f64().map(|n| n / 1048576.0),
            "gpu_cache_mb":resource["gpu_cache_bytes"].as_f64().map(|n| n / 1048576.0),
            "gpu_recommended_mb":resource["gpu_recommended_bytes"].as_f64().map(|n| n / 1048576.0),
            "gpu_memory_method":resource["gpu_memory_method"],
            "worker_rss_mb":resource["worker_process"]["rss_bytes"].as_f64().map(|n| n / 1048576.0),
            "worker_cpu_average":resource["worker_process"]["cpu_percent_process_average"],
            "sample_count":resource["observations"]["sample_count"],
            "min_available_mb":resource["observations"]["min_available_memory_bytes"].as_f64().map(|n| n / 1048576.0),
            "peak_worker_rss_mb":resource["observations"]["peak_worker_rss_bytes"].as_f64().map(|n| n / 1048576.0),
            "memory_condition":run["latest_scheduler_policy"]["memory_condition"],
            "max_concurrent_generators":run["latest_scheduler_policy"]["max_concurrent_generators"],
            "max_concurrent_reviewers":run["latest_scheduler_policy"]["max_concurrent_reviewers"],
            "max_review_requests":run["latest_scheduler_policy"]["max_review_requests"],
            "allow_generator_review_overlap":run["latest_scheduler_policy"]["allow_generator_review_overlap"],
            "allow_retake_review_overlap":run["latest_scheduler_policy"]["allow_retake_review_overlap"]
        })
    } else {
        Value::Null
    };
    Some(
        json!({"job_id":run_id,"project_id":project_id,"execution_mode":"parallel","status":status,
        "phase":active,"current_operation":operation,"progress":progress,"progress_percent":percent,
        "processing_mode":processing_mode,"processing_measuring":active == "review" && last_operation == Some("review_probe"),
        "pipeline_steps":steps,"operation_log":logs,"resource_snapshot":resource_view,"review_summary":review_summary,
        "frame_progress":frame_progress,"unit_progress":frame_progress,
        "elapsed_seconds":elapsed,"estimated_remaining_seconds":remaining,"run_metrics":metrics,
        "output_path":output.unwrap_or_default()}),
    )
}

fn scene_project_fingerprint(project: &Value) -> Result<String, String> {
    let mut snapshot = project.clone();
    if let Some(object) = snapshot.as_object_mut() {
        for key in ["status", "updated_at", "output_path"] {
            object.remove(key);
        }
    }
    if let Some(manifest) = snapshot.get_mut("manifest").and_then(Value::as_object_mut) {
        for key in ["generation_state", "exports", "active_job_id"] {
            manifest.remove(key);
        }
    }
    let bytes = serde_json::to_vec(&snapshot).map_err(|_| "invalid_request")?;
    Ok(format!("sha256:{:x}", Sha256::digest(bytes)))
}

struct SceneQualificationGuard(Arc<Inner>);
impl Drop for SceneQualificationGuard {
    fn drop(&mut self) {
        if let Ok(mut active) = self.0.scene_qualification.lock() {
            *active = None;
        }
    }
}

async fn refresh_scene_profile(
    inner: &Arc<Inner>,
    project: Option<&Value>,
) -> Result<Value, String> {
    let profile = worker_request(inner, "parallel.profile", json!({"project":project}), 45).await?;
    if profile["hardware_fingerprint"].is_null() {
        return Ok(json!({"profile":profile,"benchmark":null,"hardware_changed":false}));
    }
    let saved = storage::video_operation(
        "scene_profile_record",
        &json!({
            "hardware":profile["hardware"],"hardware_fingerprint":profile["hardware_fingerprint"],
            "benchmark_key":profile["benchmark_key"],"created_at":parallel_now()
        }),
    )?;
    Ok(
        json!({"profile":profile,"benchmark":saved["benchmark"],"hardware_changed":saved["hardware_changed"]}),
    )
}

#[tauri::command]
async fn detect_hardware_changes(worker: tauri::State<'_, WorkerManager>) -> Result<Value, String> {
    let profile = worker_request(
        &worker.0,
        "parallel.profile",
        json!({"force_hardware_refresh":true}),
        45,
    )
    .await?;
    if profile["hardware_fingerprint"].is_null() {
        return Ok(json!({"status":"unavailable"}));
    }
    let saved = storage::video_operation(
        "scene_profile_record",
        &json!({"hardware":profile["hardware"],"hardware_fingerprint":profile["hardware_fingerprint"],"created_at":parallel_now()}),
    )?;
    let status = if saved["hardware_changed"] == true {
        "changed"
    } else if saved["hardware_recorded"] == true {
        "recorded"
    } else {
        "unchanged"
    };
    Ok(json!({"status":status,"hardware":profile["hardware"]}))
}

#[tauri::command]
async fn scene_qualification_status(
    worker: tauri::State<'_, WorkerManager>,
    project_id: String,
) -> Result<Value, String> {
    let project = storage::video_operation("get", &json!({"id":project_id}))?["project"].clone();
    if project.is_null() {
        return Err("video_project_not_found".into());
    }
    let profile = refresh_scene_profile(&worker.0, Some(&project)).await?;
    let saved = storage::video_operation("scene_qualification_get", &json!({"id":project_id}))?;
    let qualification = &saved["qualification"];
    let report = if qualification.is_object()
        && qualification["report"]["schema_version"] == 3
        && !profile["profile"]["benchmark_key"].is_null()
        && qualification["report"]["profile_key"] == profile["profile"]["benchmark_key"]
        && qualification["fingerprint"] == scene_project_fingerprint(&project)?
    {
        qualification["report"].clone()
    } else {
        Value::Null
    };
    Ok(json!({"qualification":report,"machine_profile":profile}))
}

#[tauri::command]
async fn qualify_scene_generation(
    worker: tauri::State<'_, WorkerManager>,
    project_id: String,
    request_id: String,
    force_benchmark: bool,
) -> Result<Value, String> {
    if Uuid::parse_str(&request_id).is_err() {
        return Err("invalid_request".into());
    }
    let inner = worker.0.clone();
    {
        let mut active = inner
            .scene_qualification
            .lock()
            .map_err(|_| "unavailable")?;
        if active.is_some() {
            return Err("A scene qualification is already running.".into());
        }
        let projects = storage::video_operation("list", &json!({}))?;
        if projects["projects"]
            .as_array()
            .is_some_and(|rows| rows.iter().any(|p| p["status"] == "generating"))
        {
            return Err("Wait for video generation to finish before qualifying.".into());
        }
        *active = Some(request_id.clone());
        inner
            .scene_qualification_cancelled
            .store(false, Ordering::SeqCst);
    }
    let _guard = SceneQualificationGuard(inner.clone());
    let project = storage::video_operation("get", &json!({"id":project_id}))?["project"].clone();
    if project.is_null() {
        return Err("video_project_not_found".into());
    }
    let fingerprint = scene_project_fingerprint(&project)?;
    let profile = refresh_scene_profile(&inner, Some(&project)).await?;
    if inner.scene_qualification_cancelled.load(Ordering::SeqCst) {
        return Err("Scene qualification cancelled.".into());
    }
    let mut report = worker_request_with_id(
        &inner,
        request_id,
        "parallel.qualify",
        json!({"project":project,"benchmark":if force_benchmark { Value::Null } else { profile["benchmark"].clone() }}),
        18000,
    )
    .await?;
    if report["schema_version"] != 3 || report["production_enabled"] != false {
        return Err("invalid_qualification_report".into());
    }
    let current_profile = refresh_scene_profile(&inner, Some(&project)).await?;
    if current_profile["profile"]["hardware_fingerprint"]
        != profile["profile"]["hardware_fingerprint"]
        || current_profile["profile"]["benchmark_key"] != profile["profile"]["benchmark_key"]
    {
        return Err(
            "Hardware or model configuration changed during qualification. Please qualify again."
                .into(),
        );
    }
    report["profile_key"] = profile["profile"]["benchmark_key"].clone();
    let benchmark_key = &profile["profile"]["benchmark_key"];
    if !benchmark_key.is_null()
        && report["benchmark_reused"] != true
        && report["status"]
            .as_str()
            .is_some_and(|s| s.starts_with("assembly_probe_"))
        && report["serial_seconds"].as_f64().is_some_and(|n| n > 0.0)
        && report["parallel_seconds"].as_f64().is_some_and(|n| n > 0.0)
        && report["observed_render_delta_bytes"]
            .as_u64()
            .is_some_and(|n| n > 0)
    {
        let benchmark = json!({"serial_seconds":report["serial_seconds"],"parallel_seconds":report["parallel_seconds"],
            "observed_render_delta_bytes":report["observed_render_delta_bytes"],
            "observed_gpu_peak_bytes":report["observed_gpu_peak_bytes"],
            "gpu_recommended_bytes":report["gpu_recommended_bytes"]});
        let _ = storage::video_operation(
            "scene_benchmark_put",
            &json!({
                "benchmark_key":benchmark_key,"hardware_fingerprint":profile["profile"]["hardware_fingerprint"],
                "benchmark":benchmark,"created_at":parallel_now()
            }),
        );
    }
    storage::video_operation(
        "scene_qualification_put",
        &json!({
            "id":project_id,"fingerprint":fingerprint,"report":report,"created_at":parallel_now()
        }),
    )?;
    Ok(report)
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
    if operation == "parallel.qualify" && inner.scene_qualification_cancelled.load(Ordering::SeqCst)
    {
        let mut cancel = serde_json::to_vec(
            &json!({"version":PROTOCOL_VERSION,"request_id":request_id,"type":"cancel"}),
        )
        .map_err(|_| "invalid_request")?;
        cancel.push(b'\n');
        if let Ok(mut child) = inner.child.lock() {
            if let Some(child) = child.as_mut() {
                let _ = child.write(&cancel);
            }
        }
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
async fn conversation_list(worker: tauri::State<'_, WorkerManager>) -> Result<Value, String> {
    let result = worker_request(&worker.0, "conversation.list", json!({}), 30).await?;
    let Some(conversations) = result.get("conversations").and_then(Value::as_array) else {
        eprintln!("Tara conversation list IPC: error=invalid_response");
        return Err("invalid_response".into());
    };
    #[cfg(debug_assertions)]
    eprintln!("Tara conversation list IPC: rows={}", conversations.len());
    Ok(result)
}

#[tauri::command]
fn storage_protection_state() -> Result<Value, String> {
    storage::protection_state()
}

#[tauri::command]
fn set_storage_protection(mode: String) -> Result<Value, String> {
    storage::set_protection(&mode)
}

#[tauri::command]
async fn export_storage_database(database: String, encrypted: bool) -> Result<Value, String> {
    let export = storage::export_database(&database, encrypted)?;
    let filename = export
        .get("filename")
        .and_then(Value::as_str)
        .ok_or("database_export_failed")?
        .to_owned();
    let encoded = export
        .get("content_base64")
        .and_then(Value::as_str)
        .ok_or("database_export_failed")?
        .to_owned();

    let dialog_name = filename.clone();
    let selected_path = tauri::async_runtime::spawn_blocking(move || {
        rfd::FileDialog::new()
            .set_title("Export Tara database")
            .set_file_name(&dialog_name)
            .add_filter("SQLite database", &["sqlite"])
            .save_file()
    })
    .await
    .map_err(|_| "database_export_dialog_failed")?;
    let Some(path) = selected_path else {
        return Ok(json!({"cancelled": true}));
    };

    let bytes = base64::Engine::decode(&base64::engine::general_purpose::STANDARD, encoded)
        .map_err(|_| "database_export_failed")?;
    let output_path = path.clone();
    let staging_path = path.with_file_name(format!(
        ".{}.tara-export-{}.tmp",
        path.file_name()
            .and_then(|name| name.to_str())
            .unwrap_or("database.sqlite"),
        Uuid::new_v4().simple()
    ));
    tauri::async_runtime::spawn_blocking(move || -> Result<(), String> {
        let mut options = OpenOptions::new();
        options.write(true).create_new(true);
        #[cfg(unix)]
        {
            use std::os::unix::fs::OpenOptionsExt;
            options.mode(0o600);
        }
        let result = (|| {
            let mut file = options
                .open(&staging_path)
                .map_err(|_| "database_export_write_failed".to_owned())?;
            file.write_all(&bytes)
                .map_err(|_| "database_export_write_failed".to_owned())?;
            file.sync_all()
                .map_err(|_| "database_export_write_failed".to_owned())?;
            fs::rename(&staging_path, &output_path)
                .map_err(|_| "database_export_write_failed".to_owned())?;
            Ok(())
        })();
        if result.is_err() {
            let _ = fs::remove_file(&staging_path);
        }
        result
    })
    .await
    .map_err(|_| "database_export_write_failed")??;

    Ok(json!({
        "saved": true,
        "cancelled": false,
        "filename": path.file_name().and_then(|name| name.to_str()).unwrap_or(&filename),
        "path": path.to_string_lossy(),
        "encrypted": encrypted
    }))
}

#[tauri::command]
async fn begin_media_download(
    filename: String,
    transfers: tauri::State<'_, MediaDownloadTransfers>,
) -> Result<Value, String> {
    let safe_name = PathBuf::from(&filename)
        .file_name()
        .and_then(|name| name.to_str())
        .filter(|name| !name.trim().is_empty())
        .unwrap_or("media")
        .to_owned();
    let dialog_name = safe_name.clone();
    let selected_path = tauri::async_runtime::spawn_blocking(move || {
        rfd::FileDialog::new()
            .set_title("Save media file")
            .set_file_name(&dialog_name)
            .save_file()
    })
    .await
    .map_err(|_| "media_download_dialog_failed")?;
    let Some(output_path) = selected_path else {
        return Ok(json!({"cancelled": true}));
    };
    let transfer_id = Uuid::new_v4().to_string();
    let output_path_for_write = output_path.clone();
    let transfer_id_for_file = transfer_id.clone();
    let (staging_path, file) = tauri::async_runtime::spawn_blocking(move || {
        let staging_path = output_path_for_write.with_file_name(format!(
            ".{}.tara-download-{}.tmp",
            output_path_for_write
                .file_name()
                .and_then(|name| name.to_str())
                .unwrap_or("media"),
            transfer_id_for_file
        ));
        let mut options = OpenOptions::new();
        options.write(true).create_new(true);
        #[cfg(unix)]
        {
            use std::os::unix::fs::OpenOptionsExt;
            options.mode(0o600);
        }
        let file = options
            .open(&staging_path)
            .map_err(|_| "media_download_write_failed")?;
        Ok::<_, &'static str>((staging_path, file))
    })
    .await
    .map_err(|_| "media_download_write_failed")??;
    transfers
        .0
        .lock()
        .map_err(|_| "media_download_write_failed")?
        .insert(
            transfer_id.clone(),
            MediaDownloadTransfer {
                output_path,
                staging_path,
                file,
            },
        );
    Ok(json!({"cancelled": false, "transfer_id": transfer_id}))
}

#[tauri::command]
fn write_media_download_chunk(
    transfer_id: String,
    content_base64: String,
    transfers: tauri::State<'_, MediaDownloadTransfers>,
) -> Result<(), String> {
    let bytes = base64::Engine::decode(&base64::engine::general_purpose::STANDARD, content_base64)
        .map_err(|_| "media_download_failed")?;
    let mut pending = transfers
        .0
        .lock()
        .map_err(|_| "media_download_write_failed")?;
    let transfer = pending
        .get_mut(&transfer_id)
        .ok_or("media_download_expired")?;
    transfer
        .file
        .write_all(&bytes)
        .map_err(|_| "media_download_write_failed".to_owned())
}

#[tauri::command]
fn finish_media_download(
    transfer_id: String,
    transfers: tauri::State<'_, MediaDownloadTransfers>,
) -> Result<Value, String> {
    let transfer = transfers
        .0
        .lock()
        .map_err(|_| "media_download_write_failed")?
        .remove(&transfer_id)
        .ok_or("media_download_expired")?;
    let result: Result<(), String> = (|| {
        transfer
            .file
            .sync_all()
            .map_err(|_| "media_download_write_failed".to_owned())?;
        drop(transfer.file);
        fs::rename(&transfer.staging_path, &transfer.output_path)
            .map_err(|_| "media_download_write_failed".to_owned())?;
        Ok(())
    })();
    if result.is_err() {
        let _ = fs::remove_file(&transfer.staging_path);
    }
    result?;
    Ok(json!({"saved": true, "path": transfer.output_path.to_string_lossy()}))
}

#[tauri::command]
fn cancel_media_download(transfer_id: String, transfers: tauri::State<'_, MediaDownloadTransfers>) {
    if let Ok(mut pending) = transfers.0.lock() {
        if let Some(transfer) = pending.remove(&transfer_id) {
            let _ = fs::remove_file(transfer.staging_path);
        }
    }
}

fn valid_conversation_id(value: &str) -> bool {
    if value == "default" {
        return true;
    }
    let hex = value.strip_prefix("video_").unwrap_or(value);
    (16..=64).contains(&hex.len())
        && hex
            .bytes()
            .all(|byte| byte.is_ascii_hexdigit() && !byte.is_ascii_uppercase())
}

#[cfg(test)]
mod conversation_history_command_tests {
    use super::valid_conversation_id;

    #[test]
    fn accepts_supported_ids_and_rejects_malformed_ids() {
        assert!(valid_conversation_id("default"));
        assert!(valid_conversation_id("0123456789abcdef"));
        assert!(valid_conversation_id("video_0123456789abcdef"));
        assert!(!valid_conversation_id("0123456789ABCDEF"));
        assert!(!valid_conversation_id("short"));
        assert!(!valid_conversation_id(
            "video_0123456789abcdef/../../settings"
        ));
    }
}

#[tauri::command]
async fn conversation_history(
    worker: tauri::State<'_, WorkerManager>,
    conversation_id: String,
) -> Result<Value, String> {
    if !valid_conversation_id(&conversation_id) {
        return Err("invalid_request".into());
    }
    let result = worker_request(
        &worker.0,
        "conversation.history",
        json!({"conversation_id": conversation_id}),
        30,
    )
    .await?;
    let Some(messages) = result.get("messages").and_then(Value::as_array) else {
        eprintln!("Tara conversation history IPC: error=invalid_response");
        return Err("invalid_response".into());
    };
    #[cfg(debug_assertions)]
    eprintln!("Tara conversation history IPC: messages={}", messages.len());
    Ok(result)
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
    let mut body = body.unwrap_or_default();
    if body.len() > 700_000 {
        return Err("resource_limit".into());
    }
    // Older views and saved retries used the Ollama ID for curated split
    // GGUFs. Resolve those IDs before dispatch so they cannot start a pull.
    if method == "POST" && path.split('?').next() == Some("/api/models/install") {
        let request: Value = serde_json::from_str(&body).map_err(|_| "invalid_request")?;
        if let Some(id) = request["model_id"].as_str().and_then(|s| s.strip_prefix("ollama:")) {
            let catalog: Value = serde_json::from_str(include_str!("../../tara/model_adapters/catalog.json"))
                .map_err(|_| "catalog_unavailable")?;
            if let Some(entry) = catalog["text_models"].as_array().and_then(|rows|
                rows.iter().find(|row| row["id"] == id && row["gguf"].is_object())) {
                body = json!({"model_id":"hf_gguf","provider":"llama.cpp",
                    "curated_id":id,"repo":entry["gguf"]["repo"],"quant":entry["gguf"]["quant"],
                    "accepted_terms":request["accepted_terms"]}).to_string();
            }
        }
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
    // Validate the requested operation before dispatching it.
    let _ = api_permission_intent(&method, &path, &body)?;
    if path.split('?').next() == Some("/api/operation-log") {
        return operation_log_request(&method, &path);
    }
    if method == "POST" && matches!(path.split('?').next(), Some("/api/settings/skill" | "/api/settings/web-permission")) {
        let data: Value = serde_json::from_str(&body).map_err(|_| "invalid_request")?;
        let operation = if path.split('?').next() == Some("/api/settings/skill") {
            let id = data.get("id").and_then(Value::as_str).filter(|s| !s.is_empty() && s.len() <= 128).ok_or("invalid_request")?;
            let enabled = data.get("enabled").and_then(Value::as_bool).ok_or("invalid_request")?;
            ("set_skill_enabled", json!({"skill_id":id,"enabled":enabled}))
        } else {
            let permission = data.get("permission").and_then(Value::as_str).ok_or("invalid_request")?;
            let enabled = data.get("enabled").and_then(Value::as_bool).ok_or("invalid_request")?;
            ("set_web_permission", json!({"permission":permission,"enabled":enabled}))
        };
        tokio::task::spawn_blocking(move || storage::memory_operation(operation.0, &operation.1))
            .await.map_err(|_| "settings_unavailable")??;
        return Ok(LegacyResponse { status:200, headers:HashMap::from([("content-type".to_owned(),"application/json".to_owned())]),
            body:json!({"saved":true}).to_string(), body_handle:None });
    }
    let route = path.split('?').next().unwrap_or("");
    if method == "POST" && route == "/api/models/audio/download" {
        return match model_activity::start_audio_download() {
            Ok(()) => Ok(json_legacy_response(202, json!({"status":"downloading"}))),
            Err(error) => Ok(json_legacy_response(409, json!({"error":error}))),
        };
    }
    if method == "GET" && route == "/api/models/activity" {
        let mut rows = model_activity::audio_assets();
        let mut active_setup = Value::Null;
        let installed_ollama = tokio::task::spawn_blocking(model_activity::installed_ollama_models)
            .await.ok().flatten();
        if let Ok(jobs) = worker.0.gguf_jobs.lock() {
            let mut models: HashMap<String, (&GgufJob, u8)> = HashMap::new();
            for job in jobs.values() {
                let state = &job.state;
                let status = state["status"].as_str().unwrap_or("unknown");
                if matches!(status, "queued" | "running" | "cancelling") {
                    active_setup = state.clone();
                }
                let priority = match status {
                    "queued" | "running" | "cancelling" => 3,
                    "complete" => 2,
                    "cancelled" | "failed" | "interrupted" => 1,
                    _ => continue,
                };
                let key = job.plan["id"].as_str().unwrap_or_else(|| state["job_id"].as_str().unwrap_or_default()).to_owned();
                if models.get(&key).is_none_or(|(_, old)| priority > *old) {
                    models.insert(key, (job, priority));
                }
            }
            for (job, priority) in models.into_values() {
                let state = &job.state;
                let display_status = match priority { 3 => "downloading", 2 => "installed", _ => "incomplete" };
                rows.push(json!({"id":state["job_id"],"name":job.plan["name"],"kind":"model",
                    "status":display_status,"detail":state["progress"],"bytes":state["downloaded_bytes"],
                    "resumable":state["resumable"],
                    "total_bytes":state["total_bytes"],"progress_percent":state.get("download_percent").unwrap_or(&state["progress_percent"])}));
            }
        }
        // Ollama pulls are owned by the host job store, not the GGUF worker.
        if let Ok(snapshot) = authority::job_operation("list_models", &json!({})) {
            let mut pulls: HashMap<String, Value> = HashMap::new();
            if let Some(jobs) = snapshot["jobs"].as_object() {
                for (id, job) in jobs {
                    if job["kind"] == "stable_audio" {
                        if let Some(row) = rows.iter_mut().find(|row| row["id"] == "stable_audio_3_small_sfx") {
                            if row["status"] != "installed" &&
                                (matches!(job["status"].as_str(), Some("queued" | "running" | "cancelling"))
                                 || row["status"] == "missing") {
                                row["status"] = json!(if matches!(job["status"].as_str(), Some("queued" | "running" | "cancelling")) {"downloading"} else {"incomplete"});
                                row["detail"] = job["progress"].clone();
                                row["progress_percent"] = job["progress_percent"].clone();
                            }
                        }
                        continue;
                    }
                    if job["kind"] != "ollama_pull" { continue; }
                    if active_setup.is_null() && matches!(job["status"].as_str(), Some("queued" | "running" | "cancelling")) {
                        active_setup = job.clone();
                    }
                    if matches!(job["model_id"].as_str(), Some("ollama:qwen4-35b-a3b-ud-iq4-xs" | "ollama:qwen4-35b-a3b-ud-iq3-xxs")) {
                        continue;
                    }
                    let Some(model_id) = job["model_id"].as_str() else { continue };
                    let installed = model_id.strip_prefix("ollama:").is_some_and(|name|
                        installed_ollama.as_ref().is_some_and(|models| models.contains(name)));
                    let status = match job["status"].as_str() {
                        Some("queued" | "running" | "cancelling") => "downloading",
                        Some("failed" | "interrupted" | "cancelled") if installed => "installed",
                        Some("failed" | "interrupted" | "cancelled") => "incomplete",
                        _ => continue,
                    };
                    let name = match model_id {
                        "ollama:qwen4-35b-a3b-ud-iq4-xs" => "Qwen4 35B-A3B · 4-bit low-memory GGUF",
                        "ollama:qwen4-35b-a3b-ud-iq3-xxs" => "Qwen4 35B-A3B · 3-bit low-memory GGUF",
                        _ => job["model_name"].as_str().unwrap_or(model_id),
                    };
                    let row = json!({"id":id,"name":name,"kind":"ollama","status":status,
                        "detail":if status == "installed" { json!("Verified in Ollama's installed model list.") } else { job["progress"].clone() },
                        "progress_percent":if status == "installed" { json!(100) } else { job["progress_percent"].clone() },
                        "resumable":status == "incomplete" && job.get("retry_payload").is_some()});
                    // A live transfer takes priority, followed by the installed model.
                    let priority = |s: &Value| match s.as_str() {
                        Some("downloading") => 3, Some("installed") => 2, _ => 1,
                    };
                    if pulls.get(model_id).is_none_or(|old| priority(&row["status"]) > priority(&old["status"])) {
                        pulls.insert(model_id.to_owned(), row);
                    }
                }
            }
            rows.extend(pulls.into_values());
        }
        rows.sort_by_key(|row| match row["status"].as_str() {
            Some("installed") => 0, Some("downloading") => 1, _ => 2,
        });
        return Ok(json_legacy_response(200, json!({"models":rows,"active_setup":active_setup})));
    }
    static GENERATION_START: tokio::sync::Mutex<()> = tokio::sync::Mutex::const_new(());
    let _generation_start_guard = if method == "POST" && route == "/api/video/generate" {
        Some(GENERATION_START.lock().await)
    } else { None };
    if method == "POST" && route == "/api/video/generate" {
        if worker
            .0
            .scene_qualification
            .lock()
            .map_err(|_| "unavailable")?
            .is_some()
        {
            return Ok(json_legacy_response(
                409,
                json!({"error":"Wait for scene qualification to finish or cancel it first."}),
            ));
        }
        let mut data: Value = serde_json::from_str(&body).map_err(|_| "invalid_request")?;
        match data["generation_policy"].as_str().unwrap_or("resume") {
            "resume" => {}
            "fresh" => {
                if data["comparison"] == true { return Err("invalid_request".into()); }
                let project_id = data["project_id"].as_str().ok_or("invalid_request")?;
                let project = storage::video_operation("get", &json!({"id":project_id}))?;
                if project["project"]["status"] != "draft" {
                    return Ok(json_legacy_response(409, json!({"error":"Stop the current generation before starting fresh."})));
                }
                let runs = storage::video_operation("parallel_discardable_runs", &json!({"project_id":project_id}))?;
                worker_request(&worker.0, "video.discard_workspaces", json!({"project_id":project_id}), 120).await?;
                parallel_video::discard_run_files(runs["runs"].as_array().ok_or("parallel_run_read_failed")?)?;
                // Cleanup has already been performed under the generation start lock.
                data["generation_policy"] = json!("resume");
                body = serde_json::to_string(&data).map_err(|_| "invalid_request")?;
            }
            _ => return Err("invalid_generation_policy".into()),
        }
        match data
            .get("execution_mode")
            .and_then(Value::as_str)
            .unwrap_or("current")
        {
            "auto" => {
                let project_id = data["project_id"].as_str().ok_or("invalid_request")?;
                let project = storage::video_operation("get", &json!({"id":project_id}))?;
                let qualified = storage::video_operation("scene_qualification_get", &json!({"id":project_id}))
                    .ok().is_some_and(|v| v["qualification"]["report"]["status"] == "assembly_probe_passed");
                if qualified && project["project"]["target_duration"].as_f64().is_some_and(|d| d <= 30.0) {
                    match start_parallel_job(&worker.0, project_id, false, true).await {
                        Ok(job) => return Ok(json_legacy_response(202, job)),
                        Err(error) if error == "auto_serial" || error == "parallel_dispatch_disabled" => {}
                        Err(error) => return Ok(json_legacy_response(400, json!({"error":error}))),
                    }
                }
                let mut request = data;
                request["execution_mode"] = json!("current");
                body = serde_json::to_string(&request).map_err(|_| "invalid_request")?;
            }
            "parallel" => {
                let project_id = data["project_id"].as_str().ok_or("invalid_request")?;
                return match start_parallel_job(&worker.0, project_id, data["comparison"] == true, false)
                    .await
                {
                    Ok(job) => Ok(json_legacy_response(202, job)),
                    Err(error) => Ok(json_legacy_response(400, json!({"error":error}))),
                };
            }
            "current" | "fast" => {}
            _ => return Err("invalid_execution_mode".to_owned()),
        }
    }
    if let Some(id) = route.strip_prefix("/api/video/jobs/") {
        let valid_id =
            |value: &str| value.len() == 32 && value.bytes().all(|b| b.is_ascii_hexdigit());
        if method == "GET" && valid_id(id) {
            if let Some(job) = parallel_job_view(&worker.0, id) {
                return Ok(json_legacy_response(200, job));
            }
        }
        if method == "POST" {
            if let Some(id) = id.strip_suffix("/cancel").filter(|id| valid_id(id)) {
                if parallel_video::get_run(id, u64::MAX).is_ok() {
                    return match parallel_video::cancel_run(id) {
                        Ok(result) => Ok(json_legacy_response(202, result)),
                        Err(error) => Ok(json_legacy_response(409, json!({"error":error}))),
                    };
                }
            }
        }
    }
    if method == "POST" && path.split('?').next() == Some("/api/models/install") {
        let data: Value = serde_json::from_str(&body).map_err(|_| "invalid_request")?;
        if data.get("model_id").and_then(Value::as_str) == Some("hf_gguf")
            && data.get("provider").and_then(Value::as_str) == Some("llama.cpp")
        {
            let plan = worker_request(&worker.0, "model.gguf.plan", data, 30).await?;
            let mut jobs = worker.0.gguf_jobs.lock().map_err(|_| "unavailable")?;
            if let Some(existing) = jobs.values().find(|job|
                job.state["model_id"] == plan["id"] &&
                matches!(job.state["status"].as_str(), Some("queued" | "running" | "cancelling"))
            ) {
                return Ok(json_legacy_response(202, existing.state.clone()));
            }
            let job_id = Uuid::new_v4().simple().to_string();
            let job = json!({"job_id":job_id,"model_id":plan.get("id"),"model_name":plan.get("name"),
                "kind":"llama_cpp_pull","status":"queued","phase":"preflight","progress":"Preparing GGUF download…",
                "progress_percent":2,"resumable":false});
            jobs.insert(
                    job_id.clone(),
                    GgufJob {
                        state: job.clone(),
                        plan: plan.clone(),
                    },
                );
            save_gguf_jobs(&jobs);
            drop(jobs);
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
    if let Some(job_id) = model_install_job_route(&path).filter(|id| method == "GET" && worker.0.gguf_jobs.lock().ok().is_some_and(|jobs| jobs.contains_key(*id))) {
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
        if let Some(job_id) = model_install_job_route(&path).filter(|id| worker.0.gguf_jobs.lock().ok().is_some_and(|jobs| jobs.contains_key(*id))) {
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
            if let Ok(mut jobs) = worker.0.gguf_jobs.lock() {
                jobs.retain(|_, job| job.state["model_id"].as_str() != Some(model_id));
                save_gguf_jobs(&jobs);
            }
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
    // Bind model operations to the exact request approved in the host UI.
    if method == "POST" && matches!(route, "/api/models/install" | "/api/models/uninstall") {
        let mut data: Value = serde_json::from_str(&body).map_err(|_| "invalid_request")?;
        let ticket = authority::issue_model_ticket(&data, route == "/api/models/uninstall")?;
        data["_host_ticket"] = json!(ticket);
        body = data.to_string();
    } else if method == "POST" && route.starts_with("/api/models/install/") && route.ends_with("/resume") {
        let id = route.trim_start_matches("/api/models/install/").trim_end_matches("/resume");
        let request = authority::model_retry_request(id)?;
        let ticket = authority::issue_model_ticket(&request, false)?;
        body = json!({"_host_ticket":ticket}).to_string();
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
    let request_timeout = if method == "POST" && matches!(route,
        "/api/video/story-plan" | "/api/video/projects" | "/api/video/projects/update") {
        3600
    } else { 300 };
    let payload = worker_request_with_id(
        &worker.0,
        request_id,
        "legacy.api_request",
        json!({
            "method": method, "path": path, "headers": safe_headers, "body": body
        }),
        request_timeout,
    )
    .await?;
    let response = parse_legacy_response(&worker, payload)?;
    #[cfg(debug_assertions)]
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

fn gguf_jobs_path() -> Option<PathBuf> {
    storage::data_root().ok().map(|root| root.join("gguf-jobs.json"))
}

fn save_gguf_jobs(jobs: &HashMap<String, GgufJob>) {
    let Some(path) = gguf_jobs_path() else { return };
    let Some(parent) = path.parent() else { return };
    if fs::create_dir_all(parent).is_err() { return; }
    let temp = path.with_extension("json.tmp");
    if serde_json::to_vec(jobs).ok().is_some_and(|bytes| fs::write(&temp, bytes).is_ok()) {
        let _ = fs::rename(temp, path);
    }
}

fn load_gguf_jobs() -> HashMap<String, GgufJob> {
    let mut jobs: HashMap<String, GgufJob> = gguf_jobs_path()
        .and_then(|path| fs::read(path).ok())
        .and_then(|bytes| serde_json::from_slice(&bytes).ok()).unwrap_or_default();
    let root = storage::data_root().ok().map(|p| p.join("models/llama_cpp"));
    jobs.retain(|_, job| {
        let dir = job.plan["output_dir"].as_str().map(PathBuf::from);
        root.as_ref().zip(dir.as_ref()).is_some_and(|(root, dir)|
            dir.starts_with(root) && !dir.components().any(|c| matches!(c, std::path::Component::ParentDir)))
    });
    for job in jobs.values_mut() {
        let interrupted = matches!(job.state["status"].as_str(), Some("queued" | "running" | "cancelling"));
        if interrupted {
            job.state["status"] = json!("interrupted");
            job.state["phase"] = json!("download");
            job.state["progress"] = json!("Download interrupted by Tara closing. Resume to continue from partial files.");
        }
        if interrupted || matches!(job.state["status"].as_str(), Some("cancelled" | "failed" | "interrupted")) {
            let (bytes, total) = retained_gguf_bytes(&job.plan);
            let previous = job.state["downloaded_bytes"].as_u64().unwrap_or(0);
            job.state["resumable"] = json!(bytes > 0);
            if bytes == 0 {
                job.state["progress"] = json!("No retained model files remain. Start a new download to try again.");
            } else if previous > bytes {
                job.state["progress"] = json!(format!("Only {:.2} GB remains on disk; the earlier progress is no longer available.", bytes as f64 / 1e9));
            }
            job.state["downloaded_bytes"] = json!(bytes);
            job.state["download_percent"] = json!(if total > 0 { (bytes as f64 * 100.0 / total as f64).min(100.0) } else { 0.0 });
            job.state["total_bytes"] = json!(total);
            job.state["progress_percent"] = json!(if total > 0 { 5 + (bytes.saturating_mul(80) / total).min(80) } else { 5 });
        }
    }
    save_gguf_jobs(&jobs);
    jobs
}

fn retained_gguf_bytes(plan: &Value) -> (u64, u64) {
    let Some(dir) = plan["output_dir"].as_str() else { return (0, 0) };
    let mut bytes = 0u64;
    let mut total = 0u64;
    let files = plan["files"].as_array().into_iter().flatten()
        .chain(plan.get("vision_projector").filter(|v| v.is_object()).into_iter());
    for file in files {
        let Some(name) = file["filename"].as_str() else { continue };
        if name.contains('/') || name.contains('\\') { continue; }
        let expected = file["size_bytes"].as_u64().unwrap_or(0);
        let target = PathBuf::from(dir).join(name);
        let size = fs::metadata(&target).or_else(|_| fs::metadata(target.with_extension("gguf.partial")))
            .map(|m| m.len()).unwrap_or(0);
        bytes = bytes.saturating_add(if expected > 0 { size.min(expected) } else { size });
        total = total.saturating_add(expected);
    }
    (bytes, total)
}

fn update_gguf_job(inner: &Arc<Inner>, job_id: &str, fields: Value) {
    if let Ok(mut jobs) = inner.gguf_jobs.lock() {
        let persist = fields.get("status").is_some() || fields.get("phase").is_some();
        if let Some(job) = jobs.get_mut(job_id) {
            if let (Some(current), Some(next)) = (job.state.as_object_mut(), fields.as_object()) {
                current.extend(next.clone());
            }
        }
        if persist { save_gguf_jobs(&jobs); }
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
                match tauri::async_runtime::block_on(worker_request(&worker.0, "model.gguf.register", registration, 1800)) {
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
            save_gguf_jobs(&jobs);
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
        let model_id = jobs.get(job_id).ok_or("not_found")?.plan["id"].clone();
        if jobs.values().any(|other| other.plan["id"] == model_id &&
            matches!(other.state["status"].as_str(), Some("queued" | "running" | "cancelling"))) {
            return Err("This model is already downloading.".into());
        }
        let job = jobs.get_mut(job_id).ok_or("not_found")?;
        if !matches!(
            job.state["status"].as_str(),
            Some("cancelled" | "failed" | "interrupted")
        ) {
            return Err("invalid_state".into());
        }
        if retained_gguf_bytes(&job.plan).0 == 0 {
            return Err("No retained model files remain. Start a new download instead.".into());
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
        let revision = plan.get("revision").and_then(Value::as_str).unwrap_or("main");
        let prefix = plan.get("source_prefix").and_then(Value::as_str);
        if revision != "main" && (revision.len() != 40 || !revision.chars().all(|c| c.is_ascii_hexdigit()))
            || prefix.is_some_and(|p| p.is_empty() || !p.chars().all(|c| c.is_ascii_alphanumeric() || matches!(c, '-' | '_')))
        {
            return Err("invalid_request".into());
        }
        let source = prefix.map(|p| format!("{p}/{filename}")).unwrap_or_else(|| filename.to_owned());
        let url = format!(
            "https://huggingface.co/{}/resolve/{}/{}",
            plan.get("repo")
                .and_then(Value::as_str)
                .ok_or("invalid_request")?,
            revision, source
        );
        let temp = target.with_extension("gguf.partial");
        let already_verified = target.is_file()
            && sha256_file(&target).is_ok_and(|digest| digest.eq_ignore_ascii_case(expected));
        if !already_verified {
            download_verified_gguf(inner, job_id, &temp, &url, completed_bytes, total_bytes,
                spec.get("size_bytes").and_then(Value::as_u64).unwrap_or(0), expected)?;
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
            download_verified_gguf(inner, job_id, &temp, &url, completed_bytes, total_bytes,
                projector.get("size_bytes").and_then(Value::as_u64).unwrap_or(0), expected)?;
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

fn download_verified_gguf(
    inner: &Arc<Inner>, job_id: &str, temp: &std::path::Path, url: &str,
    completed_bytes: u64, total_bytes: u64, expected_bytes: u64, expected_hash: &str,
) -> Result<(), String> {
    // A successful curl exit can still leave a short transfer. Keep the
    // partial and request the remaining range before checking its hash.
    for attempt in 0..4 {
        let size = fs::metadata(temp).map(|m| m.len()).unwrap_or(0);
        if expected_bytes == 0 || size < expected_bytes {
            run_gguf_curl(inner, job_id, temp, url, completed_bytes, total_bytes, expected_bytes)?;
        }
        let size = fs::metadata(temp).map_err(|_| "download_failed")?.len();
        if expected_bytes > 0 && size < expected_bytes {
            if attempt < 3 { continue; }
            return Err("incomplete_download".into());
        }
        let digest = sha256_file(temp)?;
        if digest.eq_ignore_ascii_case(expected_hash) && (expected_bytes == 0 || size == expected_bytes) {
            return Ok(());
        }
        // Do not delete an expensive transfer or resume a corrupt full file.
        let quarantine = temp.with_extension(format!("checksum-failed-{}", Uuid::new_v4().simple()));
        fs::rename(temp, quarantine).map_err(|_| "model_storage_error")?;
        return Err("checksum_mismatch".into());
    }
    Err("incomplete_download".into())
}

fn run_gguf_curl(
    inner: &Arc<Inner>,
    job_id: &str,
    output: &std::path::Path,
    url: &str,
    completed_bytes: u64,
    total_bytes: u64,
    file_bytes: u64,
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
        let current = fs::metadata(output).map(|m| m.len()).unwrap_or(0);
        let downloaded = completed_bytes.saturating_add(if file_bytes > 0 { current.min(file_bytes) } else { current });
        let percent = if total_bytes > 0 { (5 + (downloaded.saturating_mul(80) / total_bytes).min(80)) as u8 } else { 5 };
        update_gguf_job(inner, job_id, json!({"downloaded_bytes":downloaded,"total_bytes":total_bytes,
            "progress_percent":percent,"download_percent":if total_bytes > 0 { (downloaded as f64 * 100.0 / total_bytes as f64).min(100.0) } else { 0.0 },"progress":format!("Downloading GGUF · {:.1} / {:.1} GB", downloaded as f64 / 1e9, total_bytes as f64 / 1e9)}));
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
    let scene_active = worker
        .0
        .scene_qualification
        .lock()
        .map_err(|_| "unavailable")?
        .as_deref()
        == Some(request_id.as_str());
    if scene_active {
        worker
            .0
            .scene_qualification_cancelled
            .store(true, Ordering::SeqCst);
    }
    let pending = worker
        .0
        .pending
        .lock()
        .map_err(|_| "unavailable")?
        .contains_key(&request_id);
    if !pending {
        return Ok(if scene_active { "pending" } else { "completed" });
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
    let _ = api_permission_intent(&method, &path, "")?;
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
    diagnostic_record("application", "started", json!({}));
    let previous_panic_hook = std::panic::take_hook();
    std::panic::set_hook(Box::new(move |info| {
        diagnostic_record(
            "native_panic",
            "exception",
            json!({
                "message":redact_diagnostic_text(&info.to_string()),
                "backtrace":redact_diagnostic_text(&std::backtrace::Backtrace::force_capture().to_string())
            }),
        );
        previous_panic_hook(info);
    }));
    let worker = WorkerManager(Arc::new(Inner {
        child: Mutex::new(None),
        pending: Mutex::new(HashMap::new()),
        ready: Mutex::new(None),
        alive: Mutex::new(false),
        generation: AtomicU64::new(0),
        uploads: Mutex::new(HashMap::new()),
        responses: Mutex::new(std::collections::HashSet::new()),
        authorizations: Mutex::new(HashMap::new()),
        gguf_jobs: Mutex::new(load_gguf_jobs()),
        gguf_children: Mutex::new(HashMap::new()),
        parallel_coordinators: Mutex::new(std::collections::HashSet::new()),
        parallel_jobs: Mutex::new(HashMap::new()),
        scene_qualification: Mutex::new(None),
        scene_qualification_cancelled: AtomicBool::new(false),
    }));
    let shutdown_worker = worker.clone();
    let startup_worker = worker.clone();
    tauri::Builder::default()
        .on_permission_request(|webview, kind| {
            if kind != tauri::webview::PermissionKind::Microphone {
                return tauri::webview::PermissionResponse::Default;
            }

            // Only the bundled Tara UI may request audio capture. The OS still
            // applies its own microphone privacy grant to the signed app.
            let url = webview.url().ok();
            let trusted_origin = url.as_ref().is_some_and(|url| {
                matches!(
                    (url.scheme(), url.host_str()),
                    ("tauri", Some("localhost"))
                        | ("http", Some("tauri.localhost"))
                        | ("https", Some("tauri.localhost"))
                )
            });
            let response = if trusted_origin {
                tauri::webview::PermissionResponse::Allow
            } else {
                tauri::webview::PermissionResponse::Deny
            };
            #[cfg(debug_assertions)]
            eprintln!(
                "Tara webview microphone permission: origin={}, decision={}",
                url.map(|url| url.origin().ascii_serialization())
                    .unwrap_or_else(|| "unavailable".to_owned()),
                response
            );
            response
        })
        .plugin(tauri_plugin_shell::init())
        .manage(worker.clone())
        .manage(MediaDownloadTransfers::default())
        .invoke_handler(tauri::generate_handler![
            parallel_video_asset_put,
            parallel_video_asset_get,
            parallel_video_media_asset_ref,
            parallel_video_plan_create,
            parallel_video_plan_get,
            parallel_video_run_create,
            parallel_video_run_get,
            parallel_video_run_cancel,
            parallel_video_run_evaluate,
            parallel_video_task_accept_result,
            worker_ping,
            conversation_list,
            conversation_history,
            storage_protection_state,
            set_storage_protection,
            export_storage_database,
            begin_media_download,
            write_media_download_chunk,
            finish_media_download,
            cancel_media_download,
            permission_decide,
            cancel_worker_request,
            qualify_scene_generation,
            scene_qualification_status,
            video_flow_comparison,
            video_preparation_resources,
            parallel_recovery_status,
            recover_parallel_run,
            detect_hardware_changes,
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
            // An explicit launch argument can resume one retained download.
            // Normal launches never restart cancelled downloads.
            let mut args = std::env::args().skip(1);
            while let Some(arg) = args.next() {
                if arg == "--resume-gguf-job" {
                    if let Some(job_id) = args.next() {
                        if let Err(error) = resume_gguf_download(&startup_worker.0, &job_id) {
                            eprintln!("Tara could not resume the requested download: {error}");
                        }
                    }
                }
            }
            // Storage may not have been configured yet. Run access also reconciles
            // expired leases once the protected database is available.
            std::thread::spawn(|| {
                if let Err(code) = parallel_video::reconcile_leases_on_startup() {
                    eprintln!("Tara parallel lease recovery: status=unavailable code={code}");
                }
            });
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
                model_activity::stop_audio_download();
                if let Ok(children) = shutdown_worker.0.gguf_children.lock() {
                    for child in children.values() {
                        if let Ok(mut child) = child.lock() {
                            let _ = child.kill();
                            let _ = child.wait();
                        }
                    }
                }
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
    fn web_access_permission_update_is_an_allowed_settings_mutation() {
        assert_eq!(
            api_permission_intent(
                "POST",
                "/api/settings/web-permission",
                r#"{"permission":"web_access.public_get","enabled":true}"#,
            )
            .unwrap(),
            None
        );
    }

    #[test]
    fn video_language_routes_are_available_to_the_local_api_broker() {
        assert_eq!(
            api_permission_intent("GET", "/api/video/languages", "{}").unwrap(),
            None
        );
        assert_eq!(
            api_permission_intent(
                "POST",
                "/api/video/languages",
                r#"{"language":"hi","enabled":true}"#
            )
            .unwrap(),
            None
        );
    }

    #[test]
    fn conversation_delete_permission_names_the_saved_chat() {
        let (target, question) = api_permission_intent(
            "DELETE",
            "/api/conversations/chat-123456789",
            r#"{"title":"A saved chat"}"#,
        )
        .unwrap()
        .unwrap();

        assert_eq!(target, "conversation “A saved chat”");
        assert!(question.contains("permanently delete this saved conversation"));
        assert!(question.contains("generated files not downloaded"));
        assert!(question.contains("A saved chat"));
        assert!(!question.contains("chat-123456789"));

        let (target, _) = api_permission_intent(
            "DELETE",
            "/api/conversations/video_0123456789abcdef0123456789abcdef",
            r#"{"title":"Video Project"}"#,
        )
        .unwrap()
        .unwrap();
        assert_eq!(target, "conversation “Video Project”");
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
        let vision = model_candidate(
            &recent_hub_schema,
            "Image-text-to-text",
            "image-text-to-text",
        )
        .unwrap();
        assert_eq!(vision["gguf_variants"][0]["quant"], "Q8_0");
        assert_eq!(vision["gguf_variants"][0]["size_bytes"], 175054528);
        assert_eq!(
            vision["gguf_variants"][0]["files"][0]["sha256"],
            "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
        );
        assert_eq!(
            vision["vision_projectors"][0]["sha256"],
            "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
        );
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
