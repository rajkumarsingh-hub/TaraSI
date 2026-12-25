//! Host-owned settings and tool policy for the packaged worker.
use serde_json::{json, Value};
use std::{fs, path::PathBuf, sync::{Mutex, OnceLock}};

static SETTINGS_LOCK: OnceLock<Mutex<()>> = OnceLock::new();

fn settings_path() -> Result<PathBuf, String> {
    if let Some(path) = std::env::var_os("TARA_CONFIG") {
        return Ok(PathBuf::from(path));
    }
    Ok(crate::storage::data_root()?.join("config.json"))
}

pub(crate) fn read_settings() -> Result<Value, String> {
    let path = settings_path()?;
    if !path.exists() {
        let parent = path.parent().ok_or("settings_unavailable")?;
        fs::create_dir_all(parent).map_err(|_| "settings_unavailable")?;
        let example: Value = serde_json::from_str(include_str!("../../config.example.json"))
            .map_err(|_| "settings_unavailable")?;
        crate::write_text_atomically(&path, &format!("{}\n", serde_json::to_string_pretty(&example).map_err(|_| "settings_unavailable")?))?;
    }
    let bytes = fs::read(path).map_err(|_| "settings_unavailable")?;
    if bytes.len() > 900_000 { return Err("settings_too_large".into()); }
    let data: Value = serde_json::from_slice(&bytes).map_err(|_| "settings_invalid")?;
    if !data.is_object() { return Err("settings_invalid".into()); }
    Ok(data)
}

// Worker updates cannot change grants, executable paths, endpoints, or voice
// access mode. Those require a dedicated host operation.
fn validate_preference(key: &str, value: &Value) -> bool {
    match key {
        "theme" => matches!(value.as_str(), Some("system" | "light" | "dark")),
        "response_mode" => matches!(value.as_str(), Some("casual" | "formal")),
        "speech_output_mode" => matches!(value.as_str(), Some("always" | "voice_only")),
        "context_window" | "context_window_preference" => value.as_u64().is_some_and(|n| (1..=2_000_000).contains(&n)),
        "conversation_history_limit" => matches!(value.as_str(), Some("all" | "6" | "12" | "24")) || value.as_u64().is_some_and(|n| n <= 100_000),
        "model_discovery_enabled" | "video_generation_validated" | "web_search_google_key_configured" | "web_search_brave_key_configured" => value.is_boolean(),
        "model_discovery_interval_days" | "model_discovery_schema" | "video_review_approval_percent" | "video_review_max_iterations" => value.as_u64().is_some_and(|n| n <= 100_000),
        "model_discovery_status" | "model_discovery_error" | "model_discovery_last_checked_at" |
        "model" | "model_default" | "active_language" | "video_default_language" |
        "web_search_provider" | "web_search_country" | "web_search_google_cx" => value.as_str().is_some_and(|s| s.len() <= 1024 && !s.contains('\0')),
        "voice" | "model_capabilities" | "model_capability_defaults" | "model_sources" | "model_discovery_report" => value.is_object(),
        "video_characters" | "video_characters_bin" | "video_supported_languages" | "llama_cpp_models" => value.is_array(),
        "ltx_terms_acknowledged" | "ltx25_terms_acknowledged" => value.as_f64().is_some_and(|n| n > 0.0),
        "ltx_model_path" | "ltx25_model_path" => {
            let directory = if key == "ltx_model_path" { "ltx-2.3-mlx-q4" } else { "ltx-2.5-mlx-q8" };
            dirs::home_dir().is_some_and(|home| value.as_str().is_some_and(|path|
                PathBuf::from(path) == home.join(".tara/models").join(directory) && PathBuf::from(path).is_dir()))
        }
        _ => false,
    }
}

fn save_settings(data: &Value) -> Result<(), String> {
    let text = serde_json::to_string_pretty(data).map_err(|_| "settings_invalid")?;
    if text.len() > 900_000 { return Err("settings_too_large".into()); }
    crate::write_text_atomically(&settings_path()?, &(text + "\n"))
}

pub(crate) fn settings_operation(operation: &str, payload: &Value) -> Result<Value, String> {
    let _guard = SETTINGS_LOCK.get_or_init(|| Mutex::new(())).lock().map_err(|_| "settings_unavailable")?;
    let mut current = read_settings()?;
    match operation {
        "load" => Ok(json!({"ok":true,"settings":current})),
        "update" => {
            let changes = payload.get("changes").and_then(Value::as_object).ok_or("invalid_request")?;
            let expected = payload.get("expected").and_then(Value::as_object).ok_or("invalid_request")?;
            if changes.len() > 80 { return Err("invalid_request".into()); }
            for (key, value) in changes {
                if current.get(key) == Some(value) { continue; }
                if !validate_preference(key, value) { return Err("settings_change_denied".into()); }
                if current.get(key).cloned().unwrap_or(Value::Null) != expected.get(key).cloned().unwrap_or(Value::Null) {
                    return Err("settings_conflict".into());
                }
            }
            for (key, value) in changes {
                current.as_object_mut().ok_or("settings_invalid")?.insert(key.clone(), value.clone());
            }
            save_settings(&current)?;
            Ok(json!({"ok":true}))
        }
        "voice_mode" => {
            let mode = payload.get("mode").and_then(Value::as_str).ok_or("invalid_request")?;
            let password = payload.get("password").and_then(Value::as_str).ok_or("invalid_request")?;
            if !matches!(mode, "profiles" | "open") || password.len() > 4096 { return Err("invalid_request".into()); }
            let result = crate::storage::memory_operation("verify_admin_password", &json!({"password":password}))?;
            if result["valid"] != true { return Err("admin_password_incorrect".into()); }
            current["voice_input_mode"] = json!(mode);
            save_settings(&current)?;
            Ok(json!({"ok":true}))
        }
        _ => Err("unsupported_settings_operation".into()),
    }
}

// The host owns the packaged tool inventory. Python provides schemas and
// executes only the bounded adapters after this policy check.
pub(crate) fn tool_skill(name: &str) -> Option<Option<&'static str>> {
    match name {
        "list_access" | "list_directory" | "read_file" | "search" | "write_file" |
        "create_file" | "remember" | "recall" | "manage_conversation" | "open_app" => Some(None),
        "web_search" | "web_fetch" | "web_request" => Some(Some("internet_read")),
        "create_image" => Some(Some("image_generate")),
        "create_audio_file" => Some(Some("audio_create")),
        "create_lipsync_video" => Some(Some("video_lipsync")),
        // Network adapters require their own broker and are not dispatched here.
        _ => None,
    }
}

pub(crate) fn tool_allowed(name: &str) -> Result<bool, String> {
    match tool_skill(name) {
        None => Ok(false),
        Some(None) => Ok(true),
        Some(Some(skill)) => {
            let result = crate::storage::memory_operation("skill_enabled", &json!({"skill_id":skill}))?;
            Ok(result["value"] == true)
        }
    }
}

pub(crate) fn tool_catalog() -> Result<Value, String> {
    let names = ["list_access","list_directory","read_file","search","write_file","create_file",
        "remember","recall","manage_conversation","open_app","create_image","create_audio_file","create_lipsync_video",
        "web_search","web_fetch","web_request"];
    let mut allowed = Vec::new();
    for name in names {
        if tool_allowed(name)? { allowed.push(name); }
    }
    Ok(json!({"ok":true,"names":allowed}))
}

fn media_stage_file(name: &str) -> Result<PathBuf, String> {
    if name.is_empty() || name.len() > 100 || !name.bytes().all(|c| c.is_ascii_alphanumeric() || c == b'.' || c == b'-') {
        return Err("invalid_stage".into());
    }
    let root = crate::storage::data_root()?.join("temp/media-staging").canonicalize().map_err(|_| "invalid_stage")?;
    let path = root.join(name).canonicalize().map_err(|_| "invalid_stage")?;
    if !path.starts_with(&root) || !path.is_file() { return Err("invalid_stage".into()); }
    Ok(path)
}

pub(crate) fn import_media(payload: &Value) -> Result<Value, String> {
    use sha2::{Digest, Sha256};
    use std::io::{Read, Write};
    let field = |key: &str| payload.get(key).and_then(Value::as_str).ok_or("invalid_request");
    let name = field("filename")?;
    let kind = field("kind")?;
    let source = field("source")?;
    let mime = field("mime_type")?;
    if name.is_empty() || name.len() > 240 || name.contains(['/', '\\', '\0']) ||
        !matches!(kind, "image" | "video") || !matches!(source, "uploaded" | "generated") ||
        mime.len() > 128 || !mime.starts_with(&format!("{kind}/")) {
        return Err("invalid_request".into());
    }
    let extension = std::path::Path::new(name).extension().and_then(|s| s.to_str()).ok_or("invalid_request")?.to_ascii_lowercase();
    if !matches!(extension.as_str(), "jpg" | "jpeg" | "png" | "webp" | "gif" | "bmp" | "tif" | "tiff" | "mp4" | "mov" | "m4v" | "webm" | "mkv" | "avi") {
        return Err("invalid_request".into());
    }
    let staged = media_stage_file(field("stage")?)?;
    let input = fs::File::open(staged).map_err(|_| "media_import_failed")?;
    if input.metadata().map_err(|_| "media_import_failed")?.len() > 512 * 1024 * 1024 { return Err("resource_limit".into()); }
    let root = crate::storage::data_root()?.join("media-library");
    let files = root.join("files");
    let thumbnails = root.join("thumbnails");
    fs::create_dir_all(&files).map_err(|_| "media_import_failed")?;
    fs::create_dir_all(&thumbnails).map_err(|_| "media_import_failed")?;
    let id = uuid::Uuid::new_v4().simple().to_string();
    let file_name = format!("{id}.{extension}");
    let thumbnail_name = format!("{}.jpg", uuid::Uuid::new_v4().simple());
    let target = files.join(&file_name);
    let thumb_target = thumbnails.join(&thumbnail_name);
    let result = (|| -> Result<Value, String> {
        let mut input = input;
        let mut output = fs::OpenOptions::new().write(true).create_new(true).open(&target).map_err(|_| "media_import_failed")?;
        let mut digest = Sha256::new();
        let mut buffer = [0u8; 65536];
        let mut total = 0usize;
        loop {
            let count = input.read(&mut buffer).map_err(|_| "media_import_failed")?;
            if count == 0 { break; }
            total += count;
            if total > 512 * 1024 * 1024 { return Err("resource_limit".into()); }
            digest.update(&buffer[..count]);
            output.write_all(&buffer[..count]).map_err(|_| "media_import_failed")?;
        }
        if total == 0 { return Err("invalid_request".into()); }
        output.sync_all().map_err(|_| "media_import_failed")?;
        if let Some(stage) = payload.get("thumbnail_stage").and_then(Value::as_str).filter(|s| !s.is_empty()) {
            let thumb = media_stage_file(stage)?;
            if fs::metadata(&thumb).map_err(|_| "media_import_failed")?.len() > 8 * 1024 * 1024 { return Err("resource_limit".into()); }
            let bytes = fs::read(thumb).map_err(|_| "media_import_failed")?;
            let mut file = fs::OpenOptions::new().write(true).create_new(true).open(&thumb_target).map_err(|_| "media_import_failed")?;
            file.write_all(&bytes).map_err(|_| "media_import_failed")?;
        }
        let hash = format!("sha256:{:x}", digest.finalize());
        crate::storage::media_operation("add", &json!({
            "id":id,"kind":kind,"source":source,"filename":name,"mime_type":mime,
            "file_name":file_name,"thumbnail_name":thumbnail_name,
            "width":payload["width"],"height":payload["height"],
            "aspect_ratio":payload["aspect_ratio"].as_str().unwrap_or("1:1"),
            "created_at":std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map_err(|_| "clock_error")?.as_secs_f64(),
            "content_hash":hash
        }))
    })();
    if result.is_err() {
        let _ = fs::remove_file(target);
        let _ = fs::remove_file(thumb_target);
    }
    result
}

pub(crate) fn delete_media(payload: &Value) -> Result<Value, String> {
    let result = crate::storage::media_operation("delete_permanently", payload)?;
    let root = crate::storage::data_root()?.join("media-library");
    for (field, directory) in [("file_name", "files"), ("thumbnail_name", "thumbnails")] {
        if let Some(name) = result.get(field).and_then(Value::as_str).filter(|s| !s.is_empty()) {
            if std::path::Path::new(name).file_name().and_then(|s| s.to_str()) != Some(name) {
                return Err("invalid_media_record".into());
            }
            match fs::remove_file(root.join(directory).join(name)) {
                Ok(()) => (),
                Err(error) if error.kind() == std::io::ErrorKind::NotFound => (),
                Err(_) => return Err("media_delete_failed".into()),
            }
        }
    }
    Ok(json!({"ok":true,"deleted":true}))
}

static JOBS: OnceLock<Mutex<Option<Value>>> = OnceLock::new();

fn job_path() -> Result<PathBuf, String> {
    Ok(crate::storage::data_root()?.join("host-jobs.json"))
}

fn persist_jobs(jobs: &Value) -> Result<(), String> {
    let path = job_path()?;
    let parent = path.parent().ok_or("job_store_unavailable")?;
    fs::create_dir_all(parent).map_err(|_| "job_store_unavailable")?;
    let text = serde_json::to_string(jobs).map_err(|_| "job_store_unavailable")?;
    crate::write_text_atomically(&path, &text)
}

fn load_jobs() -> Result<Value, String> {
    let path = job_path()?;
    let mut jobs = match fs::read(&path) {
        Ok(bytes) => serde_json::from_slice::<Value>(&bytes).map_err(|_| "job_store_unavailable")?,
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => json!({}),
        Err(_) => return Err("job_store_unavailable".into()),
    };
    let entries = jobs.as_object_mut().ok_or("job_store_unavailable")?;
    // Preserve resumable model downloads from the previous worker checkpoint.
    if !path.exists() {
        let legacy = crate::storage::data_root()?.join("model-installs.json");
        if let Ok(bytes) = fs::read(legacy) {
            if let Ok(old) = serde_json::from_slice::<Value>(&bytes) {
                if let Some(items) = old["jobs"].as_object() {
                    for (id, item) in items {
                        if id.len() == 32 && id.bytes().all(|b| b.is_ascii_hexdigit()) && item.is_object() {
                            let status = match item["status"].as_str() {
                                Some("complete" | "failed" | "cancelled" | "interrupted") => item["status"].as_str().unwrap_or("interrupted"),
                                _ => "interrupted",
                            };
                            entries.insert(id.clone(), json!({"kind":"model","status":status,"details":item}));
                        }
                    }
                }
            }
        }
    }
    for item in entries.values_mut() {
        if matches!(item["status"].as_str(), Some("queued" | "running" | "cancelling" | "finalizing")) {
            item["status"] = json!("interrupted");
            if item["kind"] == "model" && item["details"].is_object() {
                item["details"]["status"] = json!("interrupted");
                item["details"]["progress"] = json!("Tara restarted during this operation. Check its state before resuming.");
            }
        }
    }
    persist_jobs(&jobs)?;
    Ok(jobs)
}

fn permitted_transition(old: &str, new: &str) -> bool {
    old == new || match old {
        "queued" => matches!(new, "running" | "cancelling" | "failed" | "complete" | "cancelled"),
        "running" => matches!(new, "finalizing" | "cancelling" | "complete" | "failed" | "cancelled"),
        "finalizing" => matches!(new, "complete" | "failed"),
        "cancelling" => matches!(new, "cancelled" | "failed"),
        "interrupted" => new == "complete",
        _ => false,
    }
}

pub(crate) fn job_operation(operation: &str, payload: &Value) -> Result<Value, String> {
    let mut guard = JOBS.get_or_init(|| Mutex::new(None)).lock().map_err(|_| "job_store_unavailable")?;
    if guard.is_none() { *guard = Some(load_jobs()?); }
    let jobs = guard.as_mut().ok_or("job_store_unavailable")?;
    match operation {
        "create" => {
            let kind = payload.get("kind").and_then(Value::as_str).ok_or("invalid_request")?;
            if !matches!(kind, "chat" | "video" | "model") { return Err("invalid_request".into()); }
            let approved_request = if kind == "model" {
                let ticket = payload.get("ticket").and_then(Value::as_str).ok_or("model_authorization_required")?;
                Some(consume_model_ticket(ticket)?)
            } else { None };
            if kind == "model" && jobs.as_object().is_some_and(|items| items.values().any(|job|
                job["kind"] == "model" && matches!(job["status"].as_str(), Some("queued" | "running" | "cancelling")))) {
                return Err("model_job_active".into());
            }
            let id = uuid::Uuid::new_v4().simple().to_string();
            jobs[id.as_str()] = json!({"kind":kind,"status":"queued","details":{},"approval":approved_request});
            persist_jobs(jobs)?;
            Ok(json!({"ok":true,"job_id":id}))
        }
        "list_models" => {
            let mut result = serde_json::Map::new();
            for (id, item) in jobs.as_object().ok_or("job_store_unavailable")? {
                if item["kind"] == "model" && item["details"].is_object() && item["details"].get("job_id").is_some() {
                    let mut details = item["details"].clone();
                    details["status"] = item["status"].clone();
                    result.insert(id.clone(), details);
                }
            }
            Ok(json!({"ok":true,"jobs":result}))
        }
        "transition" | "cancel" => {
            let id = payload.get("job_id").and_then(Value::as_str).ok_or("invalid_request")?;
            let mut item = jobs.get(id).ok_or("job_not_found")?.clone();
            let old = item["status"].as_str().ok_or("invalid_job")?.to_owned();
            let status = if operation == "cancel" { "cancelling" } else {
                payload.get("status").and_then(Value::as_str).ok_or("invalid_request")?
            };
            if !permitted_transition(&old, status) { return Err("invalid_job_transition".into()); }
            let mut changed = old != status;
            item["status"] = json!(status);
            if item["kind"] == "model" {
                if let Some(details) = payload.get("details").and_then(Value::as_object) {
                    let allowed = ["job_id","model_id","model_name","kind","phase","progress","progress_percent",
                        "download_gb","retry_payload","target","status","resumable"];
                    if details.keys().any(|key| !allowed.contains(&key.as_str())) ||
                        serde_json::to_vec(details).map_err(|_| "invalid_request")?.len() > 16384 {
                        return Err("invalid_request".into());
                    }
                    let mut projection = Value::Object(details.clone());
                    projection["job_id"] = json!(id);
                    projection["status"] = json!(status);
                    changed |= item["details"] != projection;
                    item["details"] = projection;
                }
            }
            if changed {
                jobs[id] = item;
                persist_jobs(jobs)?;
            }
            Ok(json!({"ok":true,"status":status}))
        }
        _ => Err("unsupported_job_operation".into()),
    }
}

static MODEL_TICKETS: OnceLock<Mutex<std::collections::HashMap<String, (std::time::Instant, Value)>>> = OnceLock::new();

fn model_capacity() -> Result<(f64, f64), String> {
    let memory = std::process::Command::new("/usr/sbin/sysctl").args(["-n", "hw.memsize"])
        .output().map_err(|_| "hardware_unavailable")?;
    let memory = String::from_utf8_lossy(&memory.stdout).trim().parse::<f64>().map_err(|_| "hardware_unavailable")? / 1_073_741_824.0;
    let home = dirs::home_dir().ok_or("hardware_unavailable")?;
    let disk = std::process::Command::new("/bin/df").args(["-Pk"]).arg(home).output().map_err(|_| "hardware_unavailable")?;
    let text = String::from_utf8_lossy(&disk.stdout);
    let available = text.lines().last().and_then(|line| line.split_whitespace().nth(3))
        .and_then(|value| value.parse::<f64>().ok()).ok_or("hardware_unavailable")? / 1_048_576.0;
    if !memory.is_finite() || !available.is_finite() || memory <= 0.0 || available <= 0.0 {
        return Err("hardware_unavailable".into());
    }
    Ok((memory, available))
}

/// Called only after the host has received the user's approved UI request.
pub(crate) fn issue_model_ticket(request: &Value, remove: bool) -> Result<String, String> {
    let id = if remove { request.get("model_name") } else { request.get("model_id") }
        .and_then(Value::as_str).ok_or("invalid_request")?;
    if id.is_empty() || id.len() > 240 || !id.bytes().all(|c| c.is_ascii_alphanumeric() || b"._:/-".contains(&c)) {
        return Err("invalid_model".into());
    }
    if !remove {
        if request.get("accepted_terms") != Some(&Value::Bool(true)) { return Err("terms_required".into()); }
        if id == "hf_gguf" {
            let repo = request.get("repo").and_then(Value::as_str).ok_or("invalid_model")?;
            let quant = request.get("quant").and_then(Value::as_str).ok_or("invalid_model")?;
            if let Some(curated) = request.get("curated_id").and_then(Value::as_str) {
                let catalog: Value = serde_json::from_str(include_str!("../../tara/model_adapters/catalog.json"))
                    .map_err(|_| "catalog_unavailable")?;
                let entry = catalog["text_models"].as_array().and_then(|rows|
                    rows.iter().find(|row| row["id"] == curated && row["gguf"]["repo"] == repo && row["gguf"]["quant"] == quant))
                    .ok_or("unknown_model")?;
                if request.get("provider").and_then(Value::as_str) != Some("llama.cpp") { return Err("invalid_model".into()); }
                let (memory, disk) = model_capacity()?;
                let min_memory = entry["memory_gb"].as_f64().ok_or("catalog_unavailable")?;
                let size = entry["size_gb"].as_f64().ok_or("catalog_unavailable")?;
                if memory < min_memory || disk < size + 2.0 { return Err("insufficient_resources".into()); }
            } else {
            let valid_part = |s: &str| !s.is_empty() && s.bytes().all(|c| c.is_ascii_alphanumeric() || b"_.-".contains(&c));
            if !repo.split_once('/').is_some_and(|(owner, name)| valid_part(owner) && valid_part(name))
                || quant.len() > 24 || !quant.bytes().all(|c| c.is_ascii_uppercase() || c.is_ascii_digit() || c == b'_') {
                return Err("invalid_model".into());
            }
            let settings = read_settings()?;
            let candidate = settings["model_discovery_report"]["candidates"].as_array().and_then(|rows|
                rows.iter().find(|row| row["id"] == repo && matches!(row["task"].as_str(), Some("Text generation" | "Image-text-to-text"))))
                .ok_or("unknown_model")?;
            let license = candidate["license"].as_str().ok_or("unknown_model")?.to_ascii_lowercase();
            if !["apache-2.0","mit","bsd-2-clause","bsd-3-clause","isc","mpl-2.0","cc0-1.0","unlicense","zlib"].contains(&license.as_str()) {
                return Err("model_license_not_allowed".into());
            }
            let variant = candidate["gguf_variants"].as_array().and_then(|rows| rows.iter().find(|row| row["quant"] == quant))
                .ok_or("unknown_model")?;
            let bytes = variant["size_bytes"].as_u64().or_else(|| candidate["estimated_storage_bytes"].as_u64())
                .filter(|n| *n > 0).ok_or("catalog_unavailable")?;
            let size = ((bytes as f64 / 1_073_741_824.0) * 10.0).round().max(1.0) / 10.0;
            let min_memory = (size * 1.25 + 2.99).floor().max(4.0);
            let (memory, disk) = model_capacity()?;
            if memory < min_memory || disk < size + 2.0 { return Err("insufficient_resources".into()); }
            }
        } else {
            let catalog: Value = serde_json::from_str(include_str!("../../tara/model_adapters/catalog.json"))
                .map_err(|_| "catalog_unavailable")?;
            let text_id = id.strip_prefix("ollama:");
            let entry = catalog["text_models"].as_array().and_then(|rows|
                rows.iter().find(|row| text_id.is_some_and(|name| row["id"] == name)))
                .or_else(|| catalog["models"].as_array().and_then(|rows| rows.iter().find(|row| row["id"] == id)))
                .or_else(|| catalog["audio_models"].as_array().and_then(|rows| rows.iter().find(|row| row["id"] == id)))
                .ok_or("unknown_model")?;
            let (memory, disk) = model_capacity()?;
            let min_memory = entry.get("minimum_memory_gb").or_else(|| entry.get("memory_gb")).and_then(Value::as_f64).ok_or("catalog_unavailable")?;
            let size = entry.get("size_gb").and_then(Value::as_f64).ok_or("catalog_unavailable")?;
            let extra = entry.get("minimum_disk_extra_gb").and_then(Value::as_f64).unwrap_or(2.0);
            if memory < min_memory || disk < size + extra { return Err("insufficient_resources".into()); }
            if id.starts_with("ltx") && !cfg!(all(target_os = "macos", target_arch = "aarch64")) {
                return Err("unsupported_hardware".into());
            }
        }
    } else {
        let settings = read_settings()?;
        let selected = settings.get("model").and_then(Value::as_str) == Some(id) ||
            settings.get("model_capabilities").and_then(Value::as_object).is_some_and(|values|
                values.values().any(|v| v.as_str() == Some(id) || v.as_str().is_some_and(|s| s.strip_prefix("ollama:") == Some(id))));
        if selected { return Err("model_in_use".into()); }
    }
    let ticket = uuid::Uuid::new_v4().simple().to_string();
    let mut tickets = MODEL_TICKETS.get_or_init(|| Mutex::new(Default::default())).lock().map_err(|_| "unavailable")?;
    tickets.retain(|_, (created, _)| created.elapsed() < std::time::Duration::from_secs(300));
    tickets.insert(ticket.clone(), (std::time::Instant::now(), json!({"request":request,"remove":remove})));
    Ok(ticket)
}

fn consume_model_ticket(ticket: &str) -> Result<Value, String> {
    let mut tickets = MODEL_TICKETS.get_or_init(|| Mutex::new(Default::default())).lock().map_err(|_| "unavailable")?;
    let (created, request) = tickets.remove(ticket).ok_or("model_authorization_required")?;
    if created.elapsed() >= std::time::Duration::from_secs(300) { return Err("model_authorization_expired".into()); }
    Ok(request)
}

pub(crate) fn model_retry_request(id: &str) -> Result<Value, String> {
    let mut guard = JOBS.get_or_init(|| Mutex::new(None)).lock().map_err(|_| "job_store_unavailable")?;
    if guard.is_none() { *guard = Some(load_jobs()?); }
    let jobs = guard.as_ref().ok_or("job_store_unavailable")?;
    let job = jobs.get(id).ok_or("job_not_found")?;
    if job["kind"] != "model" || !matches!(job["status"].as_str(), Some("interrupted" | "failed" | "cancelled")) {
        return Err("job_not_resumable".into());
    }
    job["details"].get("retry_payload").filter(|v| v.is_object()).cloned().ok_or("job_not_resumable".into())
}
