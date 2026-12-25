//! Local model activity, including audio tools installed outside Tara.
use serde_json::{json, Value};
use std::{fs, path::Path};

/// Read the configured local Ollama inventory so old interrupted jobs cannot
/// override the actual installed state. An unavailable server is unknown.
pub fn installed_ollama_models() -> Option<std::collections::HashSet<String>> {
    use std::io::{Read, Write};
    use std::net::{SocketAddr, TcpStream};
    use std::time::Duration;
    let settings = crate::authority::read_settings().ok()?;
    let host = settings["ollama_host"].as_str().unwrap_or("http://127.0.0.1:11434");
    let authority = host.strip_prefix("http://")?.trim_end_matches('/');
    let authority = authority.strip_prefix("localhost:").map(|port| format!("127.0.0.1:{port}"))
        .unwrap_or_else(|| authority.to_owned());
    let address: SocketAddr = authority.parse().ok()?;
    if !address.ip().is_loopback() { return None; }
    let timeout = Duration::from_millis(700);
    let mut stream = TcpStream::connect_timeout(&address, timeout).ok()?;
    stream.set_read_timeout(Some(timeout)).ok()?;
    stream.set_write_timeout(Some(timeout)).ok()?;
    stream.write_all(b"GET /api/tags HTTP/1.0\r\nHost: localhost\r\nConnection: close\r\n\r\n").ok()?;
    let mut response = Vec::new();
    stream.take(4 * 1024 * 1024).read_to_end(&mut response).ok()?;
    let split = response.windows(4).position(|part| part == b"\r\n\r\n")?;
    if !response.starts_with(b"HTTP/1.0 200") && !response.starts_with(b"HTTP/1.1 200") { return None; }
    let body: Value = serde_json::from_slice(&response[split + 4..]).ok()?;
    Some(body["models"].as_array()?.iter().filter_map(|item|
        item["name"].as_str().or_else(|| item["model"].as_str()).map(str::to_owned)).collect())
}

fn allocated_bytes(path: &Path) -> u64 {
    let Ok(metadata) = fs::metadata(path) else { return 0 };
    #[cfg(unix)]
    {
        use std::os::unix::fs::MetadataExt;
        metadata.blocks().saturating_mul(512).min(metadata.len())
    }
    #[cfg(not(unix))]
    { metadata.len() }
}

pub fn audio_assets() -> Vec<Value> {
    let Some(home) = dirs::home_dir() else { return vec![] };
    let root = home.join(".tara/audio-review");
    let site = root.join("listening-venv/lib");
    let runtime = fs::read_dir(site).ok().into_iter().flatten().flatten().any(|entry| {
        entry.path().join("site-packages").read_dir().ok().into_iter().flatten().flatten()
            .any(|item| item.file_name().to_string_lossy().starts_with("mlx_audio-")
                && item.file_name().to_string_lossy().ends_with(".dist-info"))
    });
    let mut rows = Vec::new();
    let stable_ready = home.join(".tara/models/stable-audio-3-small-sfx/.ready").is_file();
    rows.push(json!({"id":"stable_audio_3_small_sfx","name":"Stable Audio 3 Small SFX","kind":"ambient_audio",
        "status":if stable_ready {"installed"} else {"missing"},
        "detail":"Generates stereo sound effects up to 120 seconds for video soundscapes."}));
    rows.push(json!({"id":"mlx-audio","name":"MLX Audio","kind":"runtime",
        "status":if runtime {"installed"} else {"missing"},
        "detail":"Python runtime for local audio models. It is not a chat or video generation model."}));
    let model = root.join("models/qwen2-audio-4bit");
    let weights = model.join("weights.safetensors");
    let partial = model.join("weights.partial");
    const TOTAL: u64 = 6_562_540_479;
    let sequential = model.join("weights.download");
    let running = AUDIO_RUNNING.load(std::sync::atomic::Ordering::SeqCst);
    if model.join(".verified").is_file() && fs::metadata(&weights).is_ok_and(|m| m.len() == TOTAL) {
        rows.push(json!({"id":"qwen2-audio","name":"Qwen2-Audio 7B 4-bit","kind":"model",
            "status":"installed","detail":"Verified local audio model","bytes":TOTAL,"total_bytes":TOTAL}));
    } else if running || sequential.is_file() {
        let bytes = fs::metadata(&sequential).map(|m| m.len()).unwrap_or(0).min(TOTAL);
        let error = fs::read_to_string(model.join(".download-error")).ok();
        rows.push(json!({"id":"qwen2-audio","name":"Qwen2-Audio 7B 4-bit","kind":"model",
            "status":if running {"downloading"} else {"incomplete"},
            "detail":if running {"Downloading or verifying the audio model".to_owned()} else {error.unwrap_or_else(|| "Transfer interrupted; resume to continue.".into())},
            "bytes":bytes,"total_bytes":TOTAL,"progress_percent":(bytes as f64 * 100.0 / TOTAL as f64).min(100.0),
            "audio_download":true}));
    } else if partial.is_file() {
        let bytes = allocated_bytes(&partial).min(TOTAL);
        rows.push(json!({"id":"qwen2-audio","name":"Qwen2-Audio 7B 4-bit","kind":"model",
            "status":"incomplete","detail":fs::read_to_string(model.join(".download-error")).unwrap_or_else(|_| "Previous sparse download stopped. Download again to create a resumable copy.".into()),
            "bytes":bytes,"total_bytes":TOTAL,"progress_percent":(bytes as f64 * 100.0 / TOTAL as f64).min(99.0),
            "audio_download":true,"estimated":true}));
    } else if weights.is_file() {
        rows.push(json!({"id":"qwen2-audio","name":"Qwen2-Audio 7B 4-bit","kind":"model",
            "status":"unverified","detail":"Weights are present but verification is pending","audio_download":true}));
    } else {
        rows.push(json!({"id":"qwen2-audio","name":"Qwen2-Audio 7B 4-bit","kind":"audio_model",
            "status":"missing","detail":"Audio understanding model for listening to speech and sounds.",
            "audio_download":true,"total_bytes":TOTAL}));
    }
    rows
}

const AUDIO_BYTES: u64 = 6_562_540_479;
const AUDIO_SHA: &str = "0967cde270ad62aa4824f0bbce283d0a2a6da2825ccf587640753c527d4174da";
static AUDIO_RUNNING: std::sync::atomic::AtomicBool = std::sync::atomic::AtomicBool::new(false);
static AUDIO_CHILD: std::sync::Mutex<Option<std::process::Child>> = std::sync::Mutex::new(None);

pub fn stop_audio_download() {
    if let Ok(mut child) = AUDIO_CHILD.lock() {
        if let Some(process) = child.as_mut() {
            let _ = process.kill();
            let _ = process.wait();
        }
    }
}

fn audio_folder() -> Option<std::path::PathBuf> {
    Some(dirs::home_dir()?.join(".tara/audio-review/models/qwen2-audio-4bit"))
}

pub fn start_audio_download() -> Result<(), String> {
    use std::sync::atomic::Ordering;
    let folder = audio_folder().ok_or("Audio model folder unavailable.")?;
    if folder.join(".verified").is_file() && folder.join("weights.safetensors").is_file() {
        return Err("The audio model is already installed.".into());
    }
    if AUDIO_RUNNING.swap(true, Ordering::SeqCst) {
        return Err("The audio download is already running.".into());
    }
    let result = std::thread::Builder::new().name("tara-audio-download".into()).spawn(move || {
        let run = || -> Result<(), String> {
            fs::create_dir_all(&folder).map_err(|_| "Could not create the audio model folder.")?;
            let partial = folder.join("weights.download");
            let error_file = folder.join(".download-error");
            let _ = fs::remove_file(&error_file);
            let url = "https://huggingface.co/mlx-community/Qwen2-Audio-7B-Instruct-4bit/resolve/c65570002626f41b4dc08b7b54f42f99f3e82e7f/weights.safetensors";
            // A sparse file from the old downloader cannot safely be resumed by length.
            // Download to a separate sequential file, retaining it across retries.
            if fs::metadata(&partial).is_ok_and(|m| m.len() > AUDIO_BYTES) {
                return Err("The new partial download exceeds the expected size.".into());
            }
            if !fs::metadata(&partial).is_ok_and(|m| m.len() == AUDIO_BYTES) {
                let child = std::process::Command::new("/usr/bin/curl")
                    .args(["--fail", "--location", "--silent", "--show-error", "--retry", "5",
                        "--retry-all-errors", "--connect-timeout", "20", "--continue-at", "-", "--output"])
                    .arg(&partial).arg(url).stdin(std::process::Stdio::null())
                    .stdout(std::process::Stdio::null()).stderr(std::process::Stdio::null())
                    .spawn().map_err(|_| "Could not start the audio download.")?;
                *AUDIO_CHILD.lock().map_err(|_| "Audio download unavailable.")? = Some(child);
                let status = loop {
                    let mut guard = AUDIO_CHILD.lock().map_err(|_| "Audio download unavailable.")?;
                    if let Some(status) = guard.as_mut().ok_or("Audio download stopped.")?
                        .try_wait().map_err(|_| "Audio download failed.")? {
                        guard.take();
                        break status;
                    }
                    drop(guard);
                    std::thread::sleep(std::time::Duration::from_millis(250));
                };
                if !status.success() { return Err("Network download failed. Resume to retry the retained transfer.".into()); }
            }
            if !fs::metadata(&partial).is_ok_and(|m| m.len() == AUDIO_BYTES)
                || super::sha256_file(&partial).as_deref() != Ok(AUDIO_SHA) {
                let _ = fs::rename(&partial, folder.join("weights.invalid"));
                return Err("Audio model checksum failed. The invalid file was retained for inspection; download again.".into());
            }
            fs::rename(&partial, folder.join("weights.safetensors")).map_err(|_| "Could not save the verified model.")?;
            fs::write(folder.join(".verified"), AUDIO_SHA).map_err(|_| "Could not save verification status.")?;
            let _ = fs::remove_file(error_file);
            // The verified replacement makes the old, untracked sparse transfer unnecessary.
            let _ = fs::remove_file(folder.join("weights.partial"));
            Ok(())
        };
        if let Err(error) = run() {
            if let Some(folder) = audio_folder() { let _ = fs::write(folder.join(".download-error"), error); }
        }
        AUDIO_RUNNING.store(false, Ordering::SeqCst);
    });
    if result.is_err() {
        AUDIO_RUNNING.store(false, Ordering::SeqCst);
        return Err("Could not start the audio download worker.".into());
    }
    Ok(())
}
