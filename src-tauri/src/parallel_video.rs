//! Rust-owned, versioned storage for the optional parallel-video plan.
//!
//! This module deliberately does not dispatch generation work. The current
//! generation path remains the only executable flow.

use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::{
    collections::{HashMap, HashSet},
    fs,
    io::Read,
    path::PathBuf,
    process::Command,
    time::SystemTime,
};
use uuid::Uuid;

// Enable only after the coordinator owns the executor and its cancellation lifecycle.
const PARALLEL_DISPATCH_ENABLED: bool = true;

pub(crate) fn dispatch_enabled() -> bool {
    PARALLEL_DISPATCH_ENABLED
}

fn required_string<'a>(value: &'a Value, key: &str) -> Result<&'a str, String> {
    value
        .get(key)
        .and_then(Value::as_str)
        .filter(|value| !value.trim().is_empty())
        .ok_or_else(|| format!("parallel_plan_invalid_{key}"))
}

fn validate_asset_ref(value: &Value, error: &str) -> Result<(), String> {
    required_string(value, "asset_id").map_err(|_| error.to_owned())?;
    let hash = required_string(value, "content_hash").map_err(|_| error.to_owned())?;
    if !hash.starts_with("sha256:")
        || hash.len() != 71
        || !hash[7..].bytes().all(|byte| byte.is_ascii_hexdigit())
    {
        return Err(error.to_owned());
    }
    Ok(())
}

fn validate_plan(plan: &Value) -> Result<(), String> {
    if plan.get("schema_version").and_then(Value::as_u64) != Some(1) {
        return Err("parallel_plan_schema_unsupported".to_owned());
    }
    required_string(plan, "project_id")?;
    let timeline = plan
        .get("timeline")
        .and_then(Value::as_object)
        .ok_or_else(|| "parallel_plan_invalid_timeline".to_owned())?;
    let frame_count = timeline
        .get("frame_count")
        .and_then(Value::as_u64)
        .filter(|count| *count > 0)
        .ok_or_else(|| "parallel_plan_invalid_frame_count".to_owned())?;
    for key in ["duration_ms", "frame_rate", "width", "height"] {
        if timeline
            .get(key)
            .and_then(Value::as_u64)
            .filter(|n| *n > 0)
            .is_none()
        {
            return Err(format!("parallel_plan_invalid_{key}"));
        }
    }

    let components = plan
        .get("shared_components")
        .and_then(Value::as_object)
        .ok_or_else(|| "parallel_plan_invalid_shared_components".to_owned())?;
    validate_asset_ref(
        components
            .get("brief_ref")
            .ok_or_else(|| "parallel_plan_invalid_brief_ref".to_owned())?,
        "parallel_plan_invalid_brief_ref",
    )?;
    for key in ["cast_refs", "environment_refs", "style_refs", "audio_refs"] {
        let refs = components
            .get(key)
            .and_then(Value::as_array)
            .ok_or_else(|| format!("parallel_plan_invalid_{key}"))?;
        for reference in refs {
            validate_asset_ref(reference, "parallel_plan_invalid_asset_ref")?;
        }
    }
    for key in ["output_policy_ref", "review_policy_ref"] {
        validate_asset_ref(
            plan.get(key)
                .ok_or_else(|| format!("parallel_plan_invalid_{key}"))?,
            "parallel_plan_invalid_policy_ref",
        )?;
    }

    let scenes = plan
        .get("scenes")
        .and_then(Value::as_array)
        .filter(|scenes| !scenes.is_empty())
        .ok_or_else(|| "parallel_plan_invalid_scenes".to_owned())?;
    let mut ids = std::collections::HashSet::new();
    let mut ranges = Vec::with_capacity(scenes.len());
    let mut dependencies = HashMap::<String, Vec<String>>::new();
    for scene in scenes {
        let id = required_string(scene, "scene_id")?;
        if !ids.insert(id.to_owned()) {
            return Err("parallel_plan_duplicate_scene_id".to_owned());
        }
        let start = scene
            .get("start_frame")
            .and_then(Value::as_u64)
            .ok_or_else(|| "parallel_plan_invalid_scene_range".to_owned())?;
        let end = scene
            .get("end_frame_exclusive")
            .and_then(Value::as_u64)
            .ok_or_else(|| "parallel_plan_invalid_scene_range".to_owned())?;
        if start >= end || end > frame_count {
            return Err("parallel_plan_scene_out_of_range".to_owned());
        }
        validate_asset_ref(
            scene
                .get("instruction_ref")
                .ok_or_else(|| "parallel_plan_invalid_scene_instruction".to_owned())?,
            "parallel_plan_invalid_scene_instruction",
        )?;
        let deps = scene
            .get("depends_on")
            .and_then(Value::as_array)
            .ok_or_else(|| "parallel_plan_invalid_scene_dependencies".to_owned())?;
        let mut parsed_deps = Vec::with_capacity(deps.len());
        for dependency in deps {
            let dependency = dependency
                .as_str()
                .filter(|value| !value.trim().is_empty())
                .ok_or_else(|| "parallel_plan_invalid_scene_dependencies".to_owned())?;
            parsed_deps.push(dependency.to_owned());
        }
        dependencies.insert(id.to_owned(), parsed_deps);
        ranges.push((start, end));
    }
    for deps in dependencies.values() {
        if deps
            .iter()
            .any(|dependency| !ids.contains(dependency.as_str()))
        {
            return Err("parallel_plan_unknown_scene_dependency".to_owned());
        }
    }
    fn visit(
        id: &str,
        deps: &HashMap<String, Vec<String>>,
        visiting: &mut HashSet<String>,
        visited: &mut HashSet<String>,
    ) -> bool {
        if visited.contains(id) {
            return true;
        }
        if !visiting.insert(id.to_owned()) {
            return false;
        }
        if deps.get(id).is_some_and(|rows| {
            rows.iter()
                .any(|dependency| !visit(dependency, deps, visiting, visited))
        }) {
            return false;
        }
        visiting.remove(id);
        visited.insert(id.to_owned());
        true
    }
    let mut visiting = HashSet::new();
    let mut visited = HashSet::new();
    for id in dependencies.keys() {
        if !visit(id, &dependencies, &mut visiting, &mut visited) {
            return Err("parallel_plan_scene_dependency_cycle".to_owned());
        }
    }
    ranges.sort_unstable();
    let mut cursor = 0;
    for (start, end) in ranges {
        if start != cursor {
            return Err("parallel_plan_scene_gap_or_overlap".to_owned());
        }
        cursor = end;
    }
    if cursor != frame_count {
        return Err("parallel_plan_scene_gap_or_overlap".to_owned());
    }
    Ok(())
}

fn content_hash(plan: &Value) -> Result<String, String> {
    let bytes = serde_json::to_vec(plan).map_err(|_| "parallel_plan_serialize_failed")?;
    let digest = Sha256::digest(bytes);
    Ok(format!("sha256:{digest:x}"))
}

/// Freeze and persist a validated plan. This does not create or start a run.
pub(crate) fn create_plan(mut plan: Value) -> Result<Value, String> {
    validate_plan(&plan)?;
    verify_plan_assets(&plan)?;
    let project_id = required_string(&plan, "project_id")?;
    let project = crate::storage::video_operation("get", &json!({"id": project_id}))?;
    if project.get("project").is_none_or(Value::is_null) {
        return Err("parallel_plan_project_not_found".to_owned());
    }
    let plan_id = Uuid::new_v4().simple().to_string();
    plan["plan_id"] = json!(plan_id);
    plan["plan_version"] = json!(1);
    plan["created_at_unix_seconds"] = json!(chrono_like_timestamp());
    let hash = content_hash(&plan)?;
    plan["content_hash"] = json!(hash);
    crate::storage::video_operation(
        "parallel_plan_create",
        &json!({"plan": plan, "created_at": chrono_like_timestamp() as f64}),
    )?;
    Ok(json!({
        "plan_id": plan_id,
        "plan_version": 1,
        "content_hash": hash,
        "stored": true,
        "execution_enabled": PARALLEL_DISPATCH_ENABLED
    }))
}

pub(crate) fn put_asset(content: Value) -> Result<Value, String> {
    let serialized =
        serde_json::to_string(&content).map_err(|_| "parallel_asset_invalid".to_owned())?;
    if serialized.len() > 2 * 1024 * 1024 {
        return Err("parallel_asset_too_large".to_owned());
    }
    let content_hash = format!("sha256:{:x}", Sha256::digest(serialized.as_bytes()));
    crate::storage::video_operation(
        "parallel_asset_put",
        &json!({
            "asset_id": content_hash,
            "content_hash": content_hash,
            "media_type": "application/json",
            "content": content,
            "created_at": chrono_like_timestamp() as f64
        }),
    )
}

/// Freeze a saved draft. LTX currently renders the complete timeline in one task.
pub(crate) fn prepare_project_plan(project: &Value, preflight: &Value) -> Result<Value, String> {
    let project_id = project["id"].as_str().ok_or("parallel_project_invalid")?;
    if project["status"] != "draft" {
        return Err("parallel_project_not_draft".to_owned());
    }
    let timeline = preflight["timeline"]
        .as_object()
        .ok_or("parallel_plan_invalid_timeline")?;
    let frames = preflight["timeline"]["frame_count"]
        .as_u64()
        .filter(|n| *n > 1)
        .ok_or("parallel_plan_invalid_frame_count")?;
    let _ = timeline;
    let mut snapshot = project.clone();
    snapshot["comparison_fingerprint"] = preflight["comparison_fingerprint"].clone();
    let paths = snapshot["manifest"]["reference_image_paths"]
        .as_array()
        .cloned()
        .unwrap_or_default();
    let mut images = Vec::new();
    for raw in &paths {
        let path = PathBuf::from(raw.as_str().ok_or("parallel_reference_invalid")?);
        let id = path
            .file_stem()
            .and_then(|s| s.to_str())
            .ok_or("parallel_reference_invalid")?;
        let reference = media_asset_ref(id)?["asset_ref"].clone();
        let handle = crate::storage::media_operation(
            "parallel_asset_handle",
            &json!({
                "id":id,"content_hash":reference["content_hash"]
            }),
        )?;
        let resolved = PathBuf::from(
            handle["file_path"]
                .as_str()
                .ok_or("parallel_reference_invalid")?,
        );
        if handle["media"]["kind"] != "image"
            || path.canonicalize().ok() != resolved.canonicalize().ok()
        {
            return Err("parallel_reference_invalid".to_owned());
        }
        images.push(reference);
    }
    snapshot["manifest"]["reference_image_paths"] = json!(vec![""; paths.len()]);
    if let Some(manifest) = snapshot["manifest"].as_object_mut() {
        manifest.remove("exports");
        manifest.remove("generation_state");
    }
    let store = |content: Value| -> Result<Value, String> {
        let stored = put_asset(content)?;
        Ok(json!({"asset_id":stored["asset_id"],"content_hash":stored["content_hash"]}))
    };
    let brief = store(json!({"kind":"project_snapshot","project":snapshot}))?;
    let review = store(preflight["review_policy"].clone())?;
    let output = store(
        json!({"kind":"output_policy","container":"mp4","subtitles":"selectable_only",
        "directory":preflight["output_directory"],"scene_execution":preflight["scene_execution"]}),
    )?;
    let schedule = preflight["scene_schedule"]
        .as_array()
        .filter(|rows| !rows.is_empty())
        .ok_or("parallel_plan_invalid_scenes")?;
    if schedule
        .last()
        .and_then(|s| s["end_frame_exclusive"].as_u64())
        != Some(frames)
    {
        return Err("parallel_plan_scene_gap_or_overlap".to_owned());
    }
    let mut scenes = Vec::new();
    let mut previous: Option<String> = None;
    for (ordinal, scene) in schedule.iter().enumerate() {
        let id = required_string(scene, "scene_id")?.to_owned();
        let instruction = store(json!({"kind":"scene_instruction","title":scene["title"],
            "start_frame":scene["start_frame"],"end_frame_exclusive":scene["end_frame_exclusive"]}))?;
        scenes.push(
            json!({"scene_id":id,"ordinal":ordinal,"start_frame":scene["start_frame"],
            "end_frame_exclusive":scene["end_frame_exclusive"],"instruction_ref":instruction,
            "depends_on":previous.iter().collect::<Vec<_>>() }),
        );
        previous = Some(id);
    }
    create_plan(
        json!({"schema_version":1,"project_id":project_id,"timeline":preflight["timeline"],
        "shared_components":{"brief_ref":brief,"cast_refs":images,"environment_refs":[],"style_refs":[],"audio_refs":[]},
        "scenes":scenes,
        "output_policy_ref":output,"review_policy_ref":review}),
    )
}

pub(crate) fn get_asset(asset_id: &str, content_hash: &str) -> Result<Value, String> {
    if let Some(media_id) = asset_id.strip_prefix("media:") {
        validate_id(media_id).map_err(|_| "parallel_asset_not_found".to_owned())?;
        return crate::storage::media_operation(
            "parallel_asset_get",
            &json!({"id":media_id,"content_hash":content_hash}),
        );
    }
    if asset_id != content_hash || !content_hash.starts_with("sha256:") || content_hash.len() != 71
    {
        return Err("parallel_asset_not_found".to_owned());
    }
    crate::storage::video_operation(
        "parallel_asset_get",
        &json!({"asset_id":asset_id,"content_hash":content_hash}),
    )
}

pub(crate) fn media_asset_ref(media_id: &str) -> Result<Value, String> {
    validate_id(media_id).map_err(|_| "parallel_asset_not_found".to_owned())?;
    crate::storage::media_operation("parallel_asset_ref", &json!({"id":media_id}))
}

pub(crate) fn task_asset_get(
    run_id: &str,
    task_id: &str,
    asset_id: &str,
    content_hash: &str,
    lease_id: &str,
    token: &str,
) -> Result<Value, String> {
    validate_id(run_id)?;
    validate_id(task_id)?;
    validate_lease_credentials(lease_id, token)?;
    crate::storage::video_operation(
        "parallel_task_asset_authorize",
        &json!({
            "run_id": run_id,
            "task_id": task_id,
            "asset_id": asset_id,
            "content_hash": content_hash,
            "lease_id": lease_id,
            "token": token,
            "created_at": chrono_like_timestamp() as f64
        }),
    )?;
    if let Some(media_id) = asset_id.strip_prefix("media:") {
        validate_id(media_id).map_err(|_| "parallel_task_asset_access_denied".to_owned())?;
        return crate::storage::media_operation(
            "parallel_asset_handle",
            &json!({"id":media_id,"content_hash":content_hash}),
        );
    }
    get_asset(asset_id, content_hash)
}

pub(crate) fn render_artifact(
    action: &str,
    run_id: &str,
    task_id: &str,
    lease_id: &str,
    token: &str,
) -> Result<Value, String> {
    validate_id(run_id)?;
    validate_id(task_id)?;
    validate_lease_credentials(lease_id, token)?;
    let scope = json!({"run_id":run_id,"task_id":task_id,"lease_id":lease_id,"token":token});
    let context = crate::storage::video_operation("parallel_task_lease_context", &scope)?;
    let stem = match context["task"]["kind"].as_str() {
        Some("generate_full_clip") => "candidate",
        Some("review_full_clip") => "reviewed",
        Some("finalize_export") => "export",
        _ => return Err("parallel_artifact_scope_invalid".to_owned()),
    };
    let root = crate::storage::data_root()?.join("parallel-video/runs");
    let dir = root.join(run_id).join(task_id);
    fs::create_dir_all(&dir).map_err(|_| "parallel_artifact_directory_failed")?;
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        fs::set_permissions(&dir, fs::Permissions::from_mode(0o700))
            .map_err(|_| "parallel_artifact_directory_failed")?;
    }
    let canonical_root =
        fs::canonicalize(&root).map_err(|_| "parallel_artifact_directory_failed")?;
    let canonical_dir = fs::canonicalize(&dir).map_err(|_| "parallel_artifact_directory_failed")?;
    if !canonical_dir.starts_with(&canonical_root) {
        return Err("parallel_artifact_scope_invalid".to_owned());
    }
    let partial = canonical_dir.join(format!("{stem}.partial.mp4"));
    let final_path = canonical_dir.join(if stem == "export" {
        format!("export-{run_id}.mp4")
    } else if stem == "reviewed" {
        "reviewed.mp4".to_owned()
    } else {
        "candidate.mp4".to_owned()
    });
    match action {
        "prepare" => {
            if partial.exists() || final_path.exists() {
                return Err("parallel_artifact_already_exists".to_owned());
            }
            Ok(json!({"ok":true,"output_path":partial.to_string_lossy()}))
        }
        "commit" => {
            if stem == "export" || stem == "reviewed" {
                dependency_candidate(run_id, task_id, lease_id, token)?;
            }
            let metadata =
                fs::symlink_metadata(&partial).map_err(|_| "parallel_artifact_missing")?;
            if !metadata.is_file() || metadata.len() == 0 || final_path.exists() {
                return Err("parallel_artifact_invalid".to_owned());
            }
            let hash = hash_artifact(&partial)?;
            fs::rename(&partial, &final_path).map_err(|_| "parallel_artifact_write_failed")?;
            let mut record = scope;
            record["content_hash"] = json!(hash);
            let mut response =
                crate::storage::video_operation("parallel_artifact_record", &record)?;
            response["file_path"] = json!(final_path.to_string_lossy());
            Ok(response)
        }
        "discard" => {
            let _ = fs::remove_file(&partial);
            Ok(json!({"ok":true}))
        }
        _ => Err("parallel_artifact_action_invalid".to_owned()),
    }
}

/// Resolve only the candidate produced by the current task's dependency.
/// The worker cannot choose a filesystem path or read another run's candidate.
pub(crate) fn dependency_candidate(
    run_id: &str,
    task_id: &str,
    lease_id: &str,
    token: &str,
) -> Result<Value, String> {
    validate_id(run_id)?;
    validate_id(task_id)?;
    validate_lease_credentials(lease_id, token)?;
    let context = crate::storage::video_operation(
        "parallel_task_lease_context",
        &json!({
            "run_id":run_id,"task_id":task_id,"lease_id":lease_id,"token":token
        }),
    )?;
    let task = &context["task"];
    if !matches!(
        task["kind"].as_str(),
        Some("review_full_clip" | "finalize_export")
    ) {
        return Err("parallel_artifact_scope_invalid".to_owned());
    }
    let run = get_run(run_id, u64::MAX)?;
    let tasks = run["tasks"]
        .as_array()
        .ok_or("parallel_run_storage_invalid")?;
    let dependency = |parent: &Value| -> Result<Value, String> {
        let ids = parent["depends_on_task_ids"]
            .as_array()
            .ok_or("parallel_task_invalid")?;
        if ids.len() != 1 {
            return Err("parallel_task_dependency_not_ready".to_owned());
        }
        tasks
            .iter()
            .find(|row| row["task_id"] == ids[0] && row["status"] == "succeeded")
            .cloned()
            .ok_or_else(|| "parallel_task_dependency_not_ready".to_owned())
    };
    let mut producer = dependency(task)?;
    if task["kind"] == "finalize_export" {
        if producer["kind"] != "review_full_clip"
            || producer["result"]["review"]["approved"].as_bool().is_none()
        {
            return Err("parallel_review_not_approved".to_owned());
        }
        let reviewed = &producer["result"]["output_refs"];
        if let Some(reference) = reviewed.as_array().and_then(|refs| refs.first()) {
            let id = producer["task_id"]
                .as_str()
                .ok_or("parallel_task_invalid")?;
            validate_id(id)?;
            if reference["asset_id"] != format!("reviewed:{run_id}:{id}") {
                return Err("parallel_artifact_scope_invalid".to_owned());
            }
            let path = crate::storage::data_root()?
                .join(format!("parallel-video/runs/{run_id}/{id}/reviewed.mp4"));
            let hash = reference["content_hash"]
                .as_str()
                .ok_or("parallel_artifact_hash_invalid")?;
            if hash_artifact(&path)? != hash {
                return Err("parallel_artifact_hash_mismatch".to_owned());
            }
            return Ok(json!({"ok":true,"file_path":path.to_string_lossy(),"asset_ref":reference}));
        }
        producer = dependency(&producer)?;
    }
    if producer["kind"] != "generate_full_clip" {
        return Err("parallel_artifact_scope_invalid".to_owned());
    }
    let producer_id = producer["task_id"]
        .as_str()
        .ok_or("parallel_task_invalid")?;
    validate_id(producer_id)?;
    let expected_id = format!("candidate:{run_id}:{producer_id}");
    let reference = producer["result"]["output_refs"]
        .as_array()
        .and_then(|refs| refs.iter().find(|r| r["asset_id"] == expected_id))
        .ok_or("parallel_artifact_missing")?;
    let expected_hash = reference["content_hash"]
        .as_str()
        .ok_or("parallel_artifact_hash_invalid")?;
    let root = crate::storage::data_root()?.join("parallel-video/runs");
    let path = root.join(run_id).join(producer_id).join("candidate.mp4");
    let canonical_root = fs::canonicalize(&root).map_err(|_| "parallel_artifact_missing")?;
    let canonical_path = fs::canonicalize(&path).map_err(|_| "parallel_artifact_missing")?;
    if !canonical_path.starts_with(&canonical_root)
        || hash_artifact(&canonical_path)? != expected_hash
    {
        return Err("parallel_artifact_hash_mismatch".to_owned());
    }
    Ok(json!({"ok":true,"file_path":canonical_path.to_string_lossy(),"asset_ref":reference}))
}

fn hash_artifact(path: &PathBuf) -> Result<String, String> {
    let mut file = fs::File::open(path).map_err(|_| "parallel_artifact_read_failed")?;
    let mut hash = Sha256::new();
    let mut buffer = [0_u8; 64 * 1024];
    loop {
        let count = file
            .read(&mut buffer)
            .map_err(|_| "parallel_artifact_read_failed")?;
        if count == 0 {
            break;
        }
        hash.update(&buffer[..count]);
    }
    Ok(format!("sha256:{:x}", hash.finalize()))
}

fn verify_plan_assets(plan: &Value) -> Result<(), String> {
    let components = plan
        .get("shared_components")
        .and_then(Value::as_object)
        .ok_or("parallel_plan_invalid_shared_components")?;
    let mut refs = vec![
        components
            .get("brief_ref")
            .ok_or("parallel_plan_invalid_brief_ref")?,
        plan.get("output_policy_ref")
            .ok_or("parallel_plan_invalid_output_policy_ref")?,
        plan.get("review_policy_ref")
            .ok_or("parallel_plan_invalid_review_policy_ref")?,
    ];
    for key in ["cast_refs", "environment_refs", "style_refs", "audio_refs"] {
        refs.extend(
            components
                .get(key)
                .and_then(Value::as_array)
                .ok_or("parallel_plan_invalid_shared_components")?,
        );
    }
    refs.extend(
        plan.get("scenes")
            .and_then(Value::as_array)
            .ok_or("parallel_plan_invalid_scenes")?
            .iter()
            .map(|scene| {
                scene
                    .get("instruction_ref")
                    .ok_or("parallel_plan_invalid_scene_instruction")
            })
            .collect::<Result<Vec<_>, _>>()?,
    );
    for reference in refs {
        let asset_id = required_string(reference, "asset_id")?;
        let content_hash = required_string(reference, "content_hash")?;
        if let Some(media_id) = asset_id.strip_prefix("media:") {
            let stored = media_asset_ref(media_id).map_err(|_| "parallel_plan_asset_not_found")?;
            if stored
                .get("asset_ref")
                .and_then(|reference| reference.get("content_hash"))
                .and_then(Value::as_str)
                != Some(content_hash)
            {
                return Err("parallel_plan_asset_hash_mismatch".to_owned());
            }
        } else {
            get_asset(asset_id, content_hash).map_err(|_| "parallel_plan_asset_not_found")?;
        }
    }
    Ok(())
}

pub(crate) fn get_plan(plan_id: &str, plan_version: u64) -> Result<Value, String> {
    if plan_id.len() != 32
        || !plan_id.bytes().all(|byte| byte.is_ascii_hexdigit())
        || plan_version != 1
    {
        return Err("parallel_plan_not_found".to_owned());
    }
    let stored = crate::storage::video_operation(
        "parallel_plan_get",
        &json!({"plan_id": plan_id, "plan_version": plan_version}),
    )?;
    let plan = stored
        .get("plan")
        .cloned()
        .ok_or_else(|| "parallel_plan_storage_invalid".to_owned())?;
    validate_plan(&plan)?;
    verify_plan_assets(&plan)?;
    if plan.get("plan_id").and_then(Value::as_str) != Some(plan_id)
        || plan.get("plan_version").and_then(Value::as_u64) != Some(plan_version)
    {
        return Err("parallel_plan_integrity_check_failed".to_owned());
    }
    let expected = plan
        .get("content_hash")
        .and_then(Value::as_str)
        .ok_or_else(|| "parallel_plan_storage_invalid".to_owned())?;
    let mut unhashed = plan.clone();
    unhashed
        .as_object_mut()
        .ok_or_else(|| "parallel_plan_storage_invalid".to_owned())?
        .remove("content_hash");
    if content_hash(&unhashed)? != expected {
        return Err("parallel_plan_integrity_check_failed".to_owned());
    }
    Ok(plan)
}

pub(crate) fn create_run(
    plan_id: &str,
    plan_version: u64,
    preparation_started: Option<f64>,
) -> Result<Value, String> {
    let plan = get_plan(plan_id, plan_version)?;
    let run_id = Uuid::new_v4().simple().to_string();
    let now = chrono_like_timestamp();
    let plan_ref = json!({
        "plan_id": plan_id,
        "plan_version": plan_version,
        "content_hash": plan["content_hash"]
    });
    let frame_count = plan["timeline"]["frame_count"]
        .as_u64()
        .ok_or("parallel_plan_invalid_frame_count")?;
    let adapter_policy = json!({
        "model_id": "ltx25_mlx_q8",
        "independent_scene_generation": false,
        "max_concurrent_generators": 1,
        "allow_generator_review_overlap": false,
        "allow_retake_review_overlap": true,
        "max_review_requests": 2,
        "audio_scope": "full_clip",
        "scene_schedule": plan["scenes"].as_array().map(|scenes| scenes.iter().map(|s| json!({
            "scene_id":s["scene_id"],"start_frame":s["start_frame"],"end_frame_exclusive":s["end_frame_exclusive"],
            "depends_on":s["depends_on"]
        })).collect::<Vec<_>>()).unwrap_or_default(),
        "reason": "The Tara LTX-2.5 MLX adapter renders one full clip; scene workers and shared multi-process model residency are not validated."
    });
    let run = json!({
        "schema_version": 1,
        "run_id": run_id,
        "execution_mode": "parallel",
        "model_id": "ltx25_mlx_q8",
        "adapter_policy": adapter_policy,
        "plan_ref": plan_ref,
        "status": "prepared",
        "created_at_unix_seconds": now,
        "updated_at_unix_seconds": now,
        "execution_enabled": PARALLEL_DISPATCH_ENABLED
    });
    let mut tasks = Vec::new();
    let task_specs = ["generate_full_clip", "review_full_clip", "finalize_export"];
    let mut prior_task_id: Option<String> = None;
    for kind in task_specs.iter() {
        let task_id = Uuid::new_v4().simple().to_string();
        let dependencies = prior_task_id.iter().cloned().collect::<Vec<_>>();
        let attempt = 1;
        let task = json!({
            "schema_version": 1,
            "run_id": run_id,
            "task_id": task_id,
            "idempotency_key": format!("{run_id}/full_clip/{attempt}/{kind}"),
            "kind": kind,
            "plan_ref": plan_ref,
            "target": {
                "start_frame": 0,
                "end_frame_exclusive": frame_count,
                "attempt": attempt
            },
            "depends_on_task_ids": dependencies,
            "input_refs": task_input_refs(&plan, kind)?,
            "limits": {},
            "status": "planned",
            "result": null,
            "created_at_unix_seconds": now
        });
        tasks.push(task);
        prior_task_id = Some(task_id);
    }
    let events = vec![
        event(
            &run_id,
            1,
            "run_created",
            now,
            json!({"execution_mode":"parallel","status":"prepared","preparation_started_at":preparation_started}),
        ),
        event(
            &run_id,
            2,
            "plan_frozen",
            now,
            json!({"plan_id":plan_id,"plan_version":plan_version,"content_hash":plan["content_hash"]}),
        ),
        event(&run_id, 3, "scheduler_policy_selected", now, adapter_policy),
        event(
            &run_id,
            4,
            "tasks_planned",
            now,
            json!({"task_count":tasks.len(),"task_kinds":task_specs}),
        ),
    ];
    crate::storage::video_operation(
        "parallel_run_create",
        &json!({"run":run,"tasks":tasks,"events":events}),
    )?;
    Ok(
        json!({"run_id":run_id,"status":"prepared","execution_enabled":PARALLEL_DISPATCH_ENABLED,"model_id":"ltx25_mlx_q8","task_count":tasks.len()}),
    )
}

fn task_input_refs(plan: &Value, kind: &str) -> Result<Vec<Value>, String> {
    let shared = plan
        .get("shared_components")
        .and_then(Value::as_object)
        .ok_or("parallel_plan_invalid_shared_components")?;
    let mut refs = Vec::new();
    let mut seen = HashSet::new();
    let mut add = |reference: &Value| -> Result<(), String> {
        validate_asset_ref(reference, "parallel_plan_invalid_asset_ref")?;
        let key = (
            reference["asset_id"]
                .as_str()
                .ok_or("parallel_plan_invalid_asset_ref")?
                .to_owned(),
            reference["content_hash"]
                .as_str()
                .ok_or("parallel_plan_invalid_asset_ref")?
                .to_owned(),
        );
        if seen.insert(key) {
            refs.push(reference.clone());
        }
        Ok(())
    };
    match kind {
        "generate_full_clip" => {
            add(shared
                .get("brief_ref")
                .ok_or("parallel_plan_invalid_brief_ref")?)?;
            for key in ["cast_refs", "environment_refs", "style_refs", "audio_refs"] {
                for reference in shared
                    .get(key)
                    .and_then(Value::as_array)
                    .ok_or("parallel_plan_invalid_shared_components")?
                {
                    add(reference)?;
                }
            }
            for scene in plan
                .get("scenes")
                .and_then(Value::as_array)
                .ok_or("parallel_plan_invalid_scenes")?
            {
                add(scene
                    .get("instruction_ref")
                    .ok_or("parallel_plan_invalid_scene_instruction")?)?;
            }
            add(plan
                .get("output_policy_ref")
                .ok_or("parallel_plan_invalid_output_policy_ref")?)?;
        }
        "review_full_clip" => {
            add(plan
                .get("output_policy_ref")
                .ok_or("parallel_plan_invalid_output_policy_ref")?)?;
            add(shared
                .get("brief_ref")
                .ok_or("parallel_plan_invalid_brief_ref")?)?;
            for key in ["cast_refs", "environment_refs", "style_refs"] {
                for reference in shared
                    .get(key)
                    .and_then(Value::as_array)
                    .ok_or("parallel_plan_invalid_shared_components")?
                {
                    add(reference)?;
                }
            }
            for scene in plan
                .get("scenes")
                .and_then(Value::as_array)
                .ok_or("parallel_plan_invalid_scenes")?
            {
                add(scene
                    .get("instruction_ref")
                    .ok_or("parallel_plan_invalid_scene_instruction")?)?;
            }
            add(plan
                .get("review_policy_ref")
                .ok_or("parallel_plan_invalid_review_policy_ref")?)?;
        }
        "finalize_export" => {
            add(shared
                .get("brief_ref")
                .ok_or("parallel_plan_invalid_brief_ref")?)?;
            add(plan
                .get("output_policy_ref")
                .ok_or("parallel_plan_invalid_output_policy_ref")?)?;
            for reference in shared
                .get("audio_refs")
                .and_then(Value::as_array)
                .ok_or("parallel_plan_invalid_audio_refs")?
            {
                add(reference)?;
            }
        }
        _ => return Err("parallel_task_kind_unsupported".to_owned()),
    }
    Ok(refs)
}

pub(crate) fn get_run(run_id: &str, after_sequence: u64) -> Result<Value, String> {
    validate_id(run_id)?;
    reconcile_leases(Some(run_id))?;
    crate::storage::video_operation(
        "parallel_run_get",
        &json!({"run_id":run_id,"after_sequence":after_sequence}),
    )
}

pub(crate) fn cancel_run(run_id: &str) -> Result<Value, String> {
    validate_id(run_id)?;
    crate::storage::video_operation("parallel_run_cancel", &json!({"run_id":run_id}))
}

pub(crate) fn discard_run_files(runs: &[Value]) -> Result<(), String> {
    let base = crate::storage::data_root()?.join("parallel-video/runs");
    for run in runs {
        let id = run.as_str().ok_or("parallel_run_read_failed")?;
        validate_id(id)?;
        let path = base.join(id);
        match std::fs::symlink_metadata(&path) {
            Ok(meta) if meta.is_dir() && !meta.file_type().is_symlink() => {
                std::fs::remove_dir_all(&path).map_err(|_| "parallel_workspace_cleanup_failed")?;
            }
            Ok(_) => return Err("parallel_workspace_cleanup_failed".into()),
            Err(error) if error.kind() == std::io::ErrorKind::NotFound => {}
            Err(_) => return Err("parallel_workspace_cleanup_failed".into()),
        }
    }
    Ok(())
}

pub(crate) fn recoverable_runs(project_id: &str) -> Result<Value, String> {
    crate::storage::video_operation("parallel_recoverable_runs", &json!({"project_id":project_id}))
}

// Recovery is explicit: a dead worker alone does not prove its renderer stopped.
pub(crate) fn recover_run(project_id: &str, run_id: &str, confirmed_stopped: bool) -> Result<Value, String> {
    if !confirmed_stopped { return Err("parallel_recovery_confirmation_required".into()); }
    validate_id(run_id)?;
    let candidates = recoverable_runs(project_id)?;
    let candidate = candidates["runs"].as_array().and_then(|runs|
        runs.iter().find(|r| r["run_id"] == run_id)).ok_or("parallel_run_not_recoverable")?;
    let mut owners = Vec::new();
    for lease in candidate["owners"].as_array().ok_or("parallel_lease_read_failed")? {
        if lease["status"] != "orphaned" { return Err("parallel_recovery_confirmation_required".into()); }
        let owner = lease["owner_id"].as_str().ok_or("parallel_lease_read_failed")?;
        let pid = owner.strip_prefix("tara-worker:").and_then(|s| s.parse::<u32>().ok())
            .filter(|pid| *pid > 1).ok_or("parallel_recovery_owner_unknown")?;
        #[cfg(unix)]
        {
            let output = std::process::Command::new("/bin/ps")
                .args(["-p", &pid.to_string(), "-o", "pid="]).output()
                .map_err(|_| "parallel_recovery_owner_unknown")?;
            if output.status.success() || !output.stdout.is_empty() {
                return Err("parallel_recovery_worker_still_running".into());
            }
            if output.status.code() != Some(1) || !output.stderr.is_empty() {
                return Err("parallel_recovery_owner_unknown".into());
            }
        }
        #[cfg(not(unix))]
        return Err("parallel_recovery_owner_unknown".into());
        owners.push(owner.to_owned());
    }
    let current = get_run(run_id, u64::MAX)?;
    let run = &current["run"];
    let plan = get_plan(run["plan_id"].as_str().ok_or("parallel_plan_invalid")?,
                        run["plan_version"].as_u64().ok_or("parallel_plan_invalid")?)?;
    if plan["project_id"] != project_id || plan["content_hash"] != run["plan_hash"] {
        return Err("parallel_plan_hash_mismatch".into());
    }
    for task in current["tasks"].as_array().ok_or("parallel_task_storage_invalid")? {
        if task["status"] != "succeeded" { continue; }
        let stem = match task["kind"].as_str() {
            Some("generate_full_clip") => "candidate",
            Some("review_full_clip") => "reviewed",
            _ => return Err("parallel_export_reconciliation_required".into()),
        };
        verify_task_artifact(run_id, task["task_id"].as_str().ok_or("parallel_task_storage_invalid")?,
            stem, task["result"]["output_refs"].as_array().ok_or("parallel_result_outputs_invalid")?)?;
    }
    crate::storage::video_operation("parallel_run_recover", &json!({"run_id":run_id,"stopped_owners":owners}))
}

pub(crate) fn evaluate_run(run_id: &str, worker_pid: Option<u32>) -> Result<Value, String> {
    validate_id(run_id)?;
    let current = get_run(run_id, u64::MAX)?;
    let run = current
        .get("run")
        .ok_or_else(|| "parallel_run_not_found".to_owned())?;
    let tasks = current
        .get("tasks")
        .and_then(Value::as_array)
        .ok_or_else(|| "parallel_run_storage_invalid".to_owned())?;
    let snapshot = sample_run_resources(run_id, worker_pid);
    let memory_condition = memory_condition(&snapshot);
    let mut ready_task_ids = Vec::new();
    for task in tasks {
        if task.get("status").and_then(Value::as_str) != Some("planned") {
            continue;
        }
        let dependencies = task
            .get("depends_on_task_ids")
            .and_then(Value::as_array)
            .cloned()
            .unwrap_or_default();
        let dependencies_complete = dependencies.iter().all(|dependency| {
            dependency
                .as_str()
                .and_then(|task_id| {
                    tasks.iter().find(|candidate| {
                        candidate.get("task_id").and_then(Value::as_str) == Some(task_id)
                    })
                })
                .is_some_and(|candidate| {
                    candidate.get("status").and_then(Value::as_str) == Some("succeeded")
                })
        });
        if dependencies_complete {
            ready_task_ids.push(task["task_id"].clone());
        }
    }
    let run_enabled = PARALLEL_DISPATCH_ENABLED;
    let resource_headroom = memory_condition == "headroom";
    let policy = json!({
        "schema_version": 1,
        "model_id": "ltx25_mlx_q8",
        "memory_condition": memory_condition,
        "ready_task_ids": ready_task_ids,
        "max_concurrent_generators": 1,
        "max_concurrent_reviewers": 1,
        "max_review_requests": 2,
        "allow_generator_review_overlap": false,
        "allow_retake_review_overlap": true,
        "defer_heavy_task_for_memory": !resource_headroom,
        "dispatch_enabled": run_enabled,
        "admitted_task_ids": if run_enabled && resource_headroom { json!(ready_task_ids) } else { json!([]) },
        "reason": if !run_enabled { "Execution remains disabled; this evaluation only records readiness and resource pressure." } else if !resource_headroom { "Available memory is below the provisional admission threshold." } else { "LTX-2.5 remains limited to one full-clip renderer; review cannot overlap render." }
    });
    let last_sequence = run
        .get("latest_event_sequence")
        .and_then(Value::as_u64)
        .unwrap_or(0);
    let now = unix_seconds();
    let events = vec![
        event(
            run_id,
            last_sequence + 1,
            "resource_sampled",
            now,
            snapshot.clone(),
        ),
        event(
            run_id,
            last_sequence + 2,
            "scheduler_policy_evaluated",
            now,
            policy.clone(),
        ),
    ];
    crate::storage::video_operation(
        "parallel_run_record_evaluation",
        &json!({"run_id":run_id,"snapshot":snapshot,"policy":policy,"events":events,"created_at":now as f64}),
    )?;
    Ok(json!({"ok":true,"run_id":run_id,"resource_snapshot":snapshot,"scheduler_policy":policy}))
}

/// Record observations during an active task without issuing another lease.
pub(crate) fn record_running_sample(run_id: &str, worker_pid: Option<u32>) -> Result<(), String> {
    validate_id(run_id)?;
    let current = get_run(run_id, u64::MAX)?;
    let mut policy = current["run"]["latest_scheduler_policy"].clone();
    if !policy.is_object() {
        return Err("parallel_scheduler_policy_invalid".to_owned());
    }
    let snapshot = sample_run_resources(run_id, worker_pid);
    policy["memory_condition"] = json!(memory_condition(&snapshot));
    policy["admitted_task_ids"] = json!([]);
    policy["observation_only"] = json!(true);
    let now = unix_seconds();
    let sample_event = event(run_id, 0, "resource_sampled", now, snapshot.clone());
    crate::storage::video_operation(
        "parallel_run_record_evaluation",
        &json!({"run_id":run_id,"snapshot":snapshot,"policy":policy,"events":[sample_event],"created_at":now as f64}),
    )?;
    Ok(())
}

/// Records a fresh admission check. Lease issuance is intentionally hard-disabled;
/// this boundary exercises dependency/status checks and audit persistence only.
pub(crate) fn claim_task(
    run_id: &str,
    task_id: &str,
    worker_pid: Option<u32>,
) -> Result<Value, String> {
    validate_id(run_id)?;
    validate_id(task_id)?;
    let snapshot = sample_run_resources(run_id, worker_pid);
    if PARALLEL_DISPATCH_ENABLED {
        reconcile_leases(None)?;
        let pid = worker_pid.ok_or("parallel_worker_unavailable")?;
        if memory_condition(&snapshot) != "headroom" {
            return Err("parallel_lease_resources_unavailable".to_owned());
        }
        let lease_id = Uuid::new_v4().simple().to_string();
        let token = format!("{}{}", Uuid::new_v4().simple(), Uuid::new_v4().simple());
        let token_hash = format!("sha256:{:x}", Sha256::digest(token.as_bytes()));
        let mut lease = crate::storage::video_operation(
            "parallel_lease_issue",
            &json!({"run_id":run_id,"task_id":task_id,"lease_id":lease_id,
                "owner_id":format!("tara-worker:{pid}"),"token_hash":token_hash,"snapshot":snapshot}),
        )?;
        lease["token"] = json!(token);
        return Ok(lease);
    }
    crate::storage::video_operation(
        "parallel_task_claim_attempt",
        &json!({
            "run_id": run_id,
            "task_id": task_id,
            "snapshot": snapshot,
            "created_at": unix_seconds() as f64
        }),
    )
}

pub(crate) fn lease_action(operation: &str, lease_id: &str, token: &str) -> Result<Value, String> {
    validate_lease_credentials(lease_id, token)?;
    let operation = match operation {
        "heartbeat" => "parallel_lease_heartbeat",
        "stop_ack" => "parallel_lease_cancel_ack",
        _ => return Err("parallel_lease_action_invalid".to_owned()),
    };
    let result =
        crate::storage::video_operation(operation, &json!({"lease_id":lease_id,"token":token}));
    if matches!(&result, Err(code) if code == "parallel_lease_expired") {
        let _ = reconcile_leases(None);
    }
    result
}

fn validate_lease_credentials(lease_id: &str, token: &str) -> Result<(), String> {
    validate_id(lease_id)?;
    if token.len() != 64 || !token.bytes().all(|byte| byte.is_ascii_hexdigit()) {
        return Err("parallel_lease_access_denied".to_owned());
    }
    Ok(())
}

pub(crate) fn reconcile_leases(run_id: Option<&str>) -> Result<Value, String> {
    if let Some(run_id) = run_id {
        validate_id(run_id)?;
    }
    crate::storage::video_operation("parallel_leases_reconcile", &json!({"run_id":run_id}))
}

pub(crate) fn reconcile_leases_on_startup() -> Result<Value, String> {
    crate::storage::video_operation("parallel_leases_reconcile", &json!({"restart":true}))
}

fn sample_run_resources(run_id: &str, worker_pid: Option<u32>) -> Value {
    let mut snapshot = sample_resources(worker_pid);
    let event = crate::storage::video_operation("parallel_run_gpu_latest", &json!({"run_id":run_id}))
        .ok().and_then(|result| result.get("event").cloned());
    if let Some(event) = event {
        let fresh = event["timestamp_unix_seconds"].as_f64()
            .is_some_and(|time| (0.0..=45.0).contains(&(unix_seconds() as f64 - time)));
        let gpu = &event["metadata"];
        if fresh {
            if let (Some(active), Some(cache)) = (gpu["active_bytes"].as_u64(), gpu["cache_bytes"].as_u64()) {
                snapshot["gpu_memory_bytes"] = json!(active.saturating_add(cache));
                snapshot["gpu_active_bytes"] = gpu["active_bytes"].clone();
                snapshot["gpu_cache_bytes"] = gpu["cache_bytes"].clone();
                snapshot["gpu_peak_bytes"] = gpu["peak_bytes"].clone();
                snapshot["gpu_recommended_bytes"] = gpu["recommended_bytes"].clone();
                snapshot["gpu_process_count"] = gpu["process_count"].clone();
                snapshot["gpu_memory_method"] = json!("MLX allocator active and cache for Tara renderers");
            }
        }
    }
    snapshot
}

pub(crate) fn sample_resources(worker_pid: Option<u32>) -> Value {
    let mut total_memory_bytes = None;
    let mut available_memory_estimate_bytes = None;
    let mut availability_method = "unavailable";
    #[cfg(target_os = "macos")]
    {
        if let Ok(output) = Command::new("sysctl").args(["-n", "hw.memsize"]).output() {
            if output.status.success() {
                total_memory_bytes = String::from_utf8_lossy(&output.stdout)
                    .trim()
                    .parse::<u64>()
                    .ok();
            }
        }
        if let Ok(output) = Command::new("vm_stat").output() {
            if output.status.success() {
                let text = String::from_utf8_lossy(&output.stdout);
                let page_size = text.lines().find_map(|line| {
                    let tail = line.split_once("page size of ")?.1;
                    tail.split_whitespace().next()?.parse::<u64>().ok()
                });
                let mut pages = 0_u64;
                for line in text.lines() {
                    let Some((label, raw)) = line.split_once(':') else {
                        continue;
                    };
                    if matches!(
                        label.trim(),
                        "Pages free" | "Pages inactive" | "Pages speculative" | "Pages purgeable"
                    ) {
                        if let Some(value) = raw.trim().trim_end_matches('.').parse::<u64>().ok() {
                            pages = pages.saturating_add(value);
                        }
                    }
                }
                if let Some(page_size) = page_size.filter(|_| pages > 0) {
                    available_memory_estimate_bytes = Some(pages.saturating_mul(page_size));
                    availability_method =
                        "vm_stat free+inactive+speculative+purgeable pages; approximate";
                }
            }
        }
    }
    let worker_process = worker_pid.and_then(|pid| {
        let output = Command::new("ps").args(["-o", "rss=,pcpu=", "-p", &pid.to_string()]).output().ok()?;
        if !output.status.success() { return None; }
        let fields = String::from_utf8_lossy(&output.stdout).split_whitespace().map(str::to_owned).collect::<Vec<_>>();
        if fields.len() < 2 { return None; }
        let rss_bytes = fields[0].parse::<u64>().ok()?.saturating_mul(1024);
        let cpu_percent_process_average = fields[1].parse::<f64>().ok().filter(|value| value.is_finite() && *value >= 0.0)?;
        Some(json!({"rss_bytes":rss_bytes,"cpu_percent_process_average":cpu_percent_process_average}))
    });
    json!({
        "sampled_at_unix_seconds": unix_seconds(),
        "cpu_count": std::thread::available_parallelism().map(usize::from).ok(),
        "total_memory_bytes": total_memory_bytes,
        "available_memory_estimate_bytes": available_memory_estimate_bytes,
        "availability_method": availability_method,
        "worker_process": worker_process,
        "gpu_memory_bytes": null,
        "gpu_memory_method": "MLX renderer telemetry unavailable"
    })
}

fn memory_condition(snapshot: &Value) -> &'static str {
    if let (Some(used), Some(limit)) = (snapshot["gpu_memory_bytes"].as_u64(),
                                       snapshot["gpu_recommended_bytes"].as_u64()) {
        if limit > 0 && used as f64 >= limit as f64 * 0.95 { return "critical"; }
        if limit > 0 && used as f64 >= limit as f64 * 0.85 { return "constrained"; }
    }
    let Some(available) = snapshot
        .get("available_memory_estimate_bytes")
        .and_then(Value::as_u64)
    else {
        return "unknown";
    };
    let total = snapshot.get("total_memory_bytes").and_then(Value::as_u64);
    if available < 2 * 1024_u64.pow(3) || total.is_some_and(|total| available < total / 10) {
        "critical"
    } else if available < 4 * 1024_u64.pow(3) || total.is_some_and(|total| available < total / 5) {
        "constrained"
    } else {
        "headroom"
    }
}

pub(crate) fn accept_task_result(result: Value) -> Result<Value, String> {
    if result.get("schema_version").and_then(Value::as_u64) != Some(1) {
        return Err("parallel_result_schema_unsupported".to_owned());
    }
    let run_id = required_string(&result, "run_id")?;
    let task_id = required_string(&result, "task_id")?;
    let lease_id = required_string(&result, "lease_id")?;
    let lease_token = required_string(&result, "lease_token")?;
    validate_id(run_id)?;
    validate_id(task_id)?;
    validate_lease_credentials(lease_id, lease_token)?;
    let current = get_run(run_id, u64::MAX)?;
    let tasks = current
        .get("tasks")
        .and_then(Value::as_array)
        .ok_or_else(|| "parallel_run_storage_invalid".to_owned())?;
    let task = tasks
        .iter()
        .find(|task| task.get("task_id").and_then(Value::as_str) == Some(task_id))
        .ok_or_else(|| "parallel_task_not_found".to_owned())?;
    for key in ["idempotency_key", "plan_ref"] {
        if result.get(key) != task.get(key) {
            return Err("parallel_result_scope_mismatch".to_owned());
        }
    }
    let task_status = required_string(&result, "status")?;
    if !matches!(task_status, "succeeded" | "failed") {
        return Err("parallel_result_status_invalid".to_owned());
    }
    let started = result
        .get("started_at_unix_seconds")
        .and_then(Value::as_u64)
        .ok_or("parallel_result_time_invalid")?;
    let finished = result
        .get("finished_at_unix_seconds")
        .and_then(Value::as_u64)
        .filter(|finished| *finished >= started)
        .ok_or("parallel_result_time_invalid")?;
    let mut normalized = json!({
        "schema_version": 1,
        "run_id": run_id,
        "task_id": task_id,
        "idempotency_key": task["idempotency_key"],
        "plan_ref": task["plan_ref"],
        "status": task_status,
        "started_at_unix_seconds": started,
        "finished_at_unix_seconds": finished
    });
    let mut published_created = None;
    if task_status == "succeeded" {
        let target = task.get("target").ok_or("parallel_task_invalid")?;
        match task.get("kind").and_then(Value::as_str) {
            Some("generate_full_clip") => {
                let covered = result
                    .get("covered_range")
                    .ok_or("parallel_result_range_invalid")?;
                for key in ["start_frame", "end_frame_exclusive"] {
                    if covered.get(key) != target.get(key) {
                        return Err("parallel_result_range_invalid".to_owned());
                    }
                }
                let outputs = safe_output_refs(&result)?;
                verify_task_artifact(run_id, task_id, "candidate", &outputs)?;
                normalized["covered_range"] = json!({"start_frame":target["start_frame"],"end_frame_exclusive":target["end_frame_exclusive"]});
                normalized["output_refs"] = json!(outputs);
            }
            Some("review_full_clip") => {
                let review = result
                    .get("review")
                    .and_then(Value::as_object)
                    .ok_or("parallel_result_review_invalid")?;
                let score = bounded_score(review.get("score"))?;
                let prompt_match_score = bounded_score(review.get("prompt_match_score"))?;
                let approval_percent = bounded_score(review.get("approval_percent"))?;
                let prompt_match_threshold = bounded_score(review.get("prompt_match_threshold"))?;
                let plan_ref = &task["plan_ref"];
                let plan = get_plan(
                    plan_ref["plan_id"]
                        .as_str()
                        .ok_or("parallel_result_review_invalid")?,
                    plan_ref["plan_version"]
                        .as_u64()
                        .ok_or("parallel_result_review_invalid")?,
                )?;
                let policy_ref = &plan["review_policy_ref"];
                let policy = get_asset(
                    policy_ref["asset_id"]
                        .as_str()
                        .ok_or("parallel_result_review_invalid")?,
                    policy_ref["content_hash"]
                        .as_str()
                        .ok_or("parallel_result_review_invalid")?,
                )?;
                if policy["content"]["kind"] != "review_policy"
                    || policy["content"]["approval_percent"].as_u64() != Some(approval_percent)
                    || (prompt_match_threshold != 98 && prompt_match_threshold != approval_percent)
                {
                    return Err("parallel_result_review_invalid".to_owned());
                }
                let transitions_checked = review
                    .get("transitions_checked")
                    .and_then(Value::as_u64)
                    .ok_or("parallel_result_review_invalid")?;
                let expected_pairs = target["end_frame_exclusive"]
                    .as_u64()
                    .and_then(|end| {
                        target["start_frame"]
                            .as_u64()
                            .and_then(|start| end.checked_sub(start))
                    })
                    .and_then(|count| count.checked_sub(1))
                    .ok_or("parallel_result_review_invalid")?;
                let review_available = review
                    .get("review_available")
                    .and_then(Value::as_bool)
                    .unwrap_or(true);
                let review_mode = review.get("review_mode").and_then(Value::as_str).unwrap_or("full");
                let planned_pairs = review.get("planned_pairs").and_then(Value::as_u64).unwrap_or(0);
                let valid_coverage = match review_mode {
                    "full" => transitions_checked == expected_pairs,
                    "targeted" => planned_pairs > 0 && planned_pairs <= transitions_checked
                        && transitions_checked <= expected_pairs,
                    _ => false,
                };
                if (review_available && !valid_coverage)
                    || (!review_available && transitions_checked != 0)
                {
                    return Err("parallel_result_review_invalid".to_owned());
                }
                let approved = review
                    .get("approved")
                    .and_then(Value::as_bool)
                    .ok_or("parallel_result_review_invalid")?;
                if !review_available && (approved || score != 0 || prompt_match_score != 0) {
                    return Err("parallel_result_review_invalid".to_owned());
                }
                let output_ref = &plan["output_policy_ref"];
                let output_policy = get_asset(
                    output_ref["asset_id"]
                        .as_str()
                        .ok_or("parallel_result_review_invalid")?,
                    output_ref["content_hash"]
                        .as_str()
                        .ok_or("parallel_result_review_invalid")?,
                )?;
                let scene_policy = &output_policy["content"]["scene_execution"];
                if scene_policy["mode"] == "qualified_scenes" {
                    let schedule = scene_policy["scene_schedule"]
                        .as_array()
                        .ok_or("parallel_result_review_invalid")?;
                    let continuity = result
                        .get("continuity")
                        .ok_or("parallel_result_review_invalid")?;
                    let seams = continuity["seams"]
                        .as_array()
                        .ok_or("parallel_result_review_invalid")?;
                    if schedule.len() < 2
                        || seams.len() != schedule.len() - 1
                        || continuity["threshold"].as_u64() != Some(approval_percent)
                    {
                        return Err("parallel_result_review_invalid".to_owned());
                    }
                    let mut all_passed = true;
                    let mut normalized_seams = Vec::new();
                    for (seam, scene) in seams.iter().zip(schedule.iter().skip(1)) {
                        let frame = seam["frame"]
                            .as_u64()
                            .ok_or("parallel_result_review_invalid")?;
                        let score = bounded_score(seam.get("score"))?;
                        let confident = seam["confident"]
                            .as_bool()
                            .ok_or("parallel_result_review_invalid")?;
                        let passed = seam["passed"]
                            .as_bool()
                            .ok_or("parallel_result_review_invalid")?;
                        if scene["start_frame"].as_u64() != Some(frame)
                            || passed != (confident && score >= approval_percent)
                        {
                            return Err("parallel_result_review_invalid".to_owned());
                        }
                        let mut scores = serde_json::Map::new();
                        if confident {
                            for key in ["identity", "wardrobe", "environment", "props"] {
                                scores.insert(
                                    key.to_owned(),
                                    json!(bounded_score(seam["scores"].get(key))?),
                                );
                            }
                            if scores.values().filter_map(Value::as_u64).min() != Some(score) {
                                return Err("parallel_result_review_invalid".to_owned());
                            }
                        } else if score != 0 {
                            return Err("parallel_result_review_invalid".to_owned());
                        }
                        all_passed &= passed;
                        normalized_seams.push(json!({"frame":frame,"score":score,"passed":passed,
                            "confident":confident,"scores":scores}));
                    }
                    if continuity["passed"].as_bool() != Some(all_passed)
                        || (approved && !all_passed)
                    {
                        return Err("parallel_result_review_invalid".to_owned());
                    }
                    normalized["continuity"] = json!({"threshold":approval_percent,"passed":all_passed,"seams":normalized_seams});
                }
                let status = review
                    .get("status")
                    .and_then(Value::as_str)
                    .filter(|status| matches!(*status, "passed" | "attention"))
                    .ok_or("parallel_result_review_invalid")?;
                let object_status = review["object_provenance_status"].as_str()
                    .filter(|s| matches!(*s, "reviewed" | "unverified"));
                if approved && object_status == Some("unverified") {
                    return Err("parallel_result_review_invalid".to_owned());
                }
                if approved
                    != (status == "passed"
                        && score >= approval_percent
                        && prompt_match_score >= prompt_match_threshold)
                {
                    return Err("parallel_result_review_invalid".to_owned());
                }
                normalized["review"] = json!({"score":score,"prompt_match_score":prompt_match_score,"approval_percent":approval_percent,"prompt_match_threshold":prompt_match_threshold,"transitions_checked":transitions_checked,"review_mode":review_mode,"planned_pairs":planned_pairs,"review_available":review_available,"approved":approved,"status":status,"object_provenance_status":object_status});
                if result.get("output_refs").is_some() {
                    let outputs = safe_output_refs(&result)?;
                    verify_task_artifact(run_id, task_id, "reviewed", &outputs)?;
                    normalized["output_refs"] = json!(outputs);
                }
                if let Some(repair) = result.get("repair") {
                    let attempts = repair["attempts"]
                        .as_u64()
                        .filter(|n| *n <= 10)
                        .ok_or("parallel_result_review_invalid")?;
                    let max_attempts = policy["content"]["max_attempts"].as_u64().unwrap_or(1);
                    if max_attempts == 0 || max_attempts > 10 || attempts >= max_attempts {
                        return Err("parallel_result_review_invalid".to_owned());
                    }
                    let ranges = repair["unresolved_ranges"]
                        .as_array()
                        .filter(|r| r.len() <= 10000)
                        .ok_or("parallel_result_review_invalid")?;
                    let end = target["end_frame_exclusive"]
                        .as_u64()
                        .ok_or("parallel_result_range_invalid")?;
                    for range in ranges {
                        let start = range["start"]
                            .as_u64()
                            .ok_or("parallel_result_range_invalid")?;
                        let stop = range["end"]
                            .as_u64()
                            .filter(|n| *n > start && *n <= end)
                            .ok_or("parallel_result_range_invalid")?;
                        let _ = stop;
                    }
                    if approved && !ranges.is_empty() {
                        return Err("parallel_result_review_invalid".to_owned());
                    }
                    let adjustments = repair
                        .get("adjusted_ranges")
                        .and_then(Value::as_array)
                        .cloned()
                        .unwrap_or_default();
                    if adjustments.len() > 10000
                        || adjustments.iter().any(|range| {
                            match (range["start"].as_u64(), range["end"].as_u64()) {
                                (Some(start), Some(stop)) => stop <= start || stop > end,
                                _ => true,
                            }
                        })
                    {
                        return Err("parallel_result_range_invalid".to_owned());
                    }
                    let seam_history = repair
                        .get("seam_history")
                        .and_then(Value::as_array)
                        .cloned()
                        .unwrap_or_default();
                    let schedule = scene_policy["scene_schedule"].as_array();
                    if seam_history.len() > 10000
                        || seam_history.iter().any(|entry| {
                            let frame = entry["frame"].as_u64();
                            let valid_frame = frame.is_some_and(|f| {
                                schedule.is_some_and(|rows| {
                                    rows.iter()
                                        .skip(1)
                                        .any(|s| s["start_frame"].as_u64() == Some(f))
                                })
                            });
                            !valid_frame
                                || !entry["attempt"]
                                    .as_u64()
                                    .is_some_and(|n| n > 0 && n < max_attempts)
                                || !entry["previous_score"].as_u64().is_some_and(|n| n <= 100)
                                || !entry["candidate_score"].as_u64().is_some_and(|n| n <= 100)
                                || entry["accepted"].as_bool().is_none()
                        })
                    {
                        return Err("parallel_result_review_invalid".to_owned());
                    }
                    let seam_history: Vec<Value> = seam_history.iter().map(|entry| json!({
                        "frame":entry["frame"],"attempt":entry["attempt"],"previous_score":entry["previous_score"],
                        "candidate_score":entry["candidate_score"],"accepted":entry["accepted"]
                    })).collect();
                    normalized["repair"] = json!({"attempts":attempts,"unresolved_ranges":ranges,
                        "adjusted_ranges":adjustments,"seam_history":seam_history});
                }
            }
            Some("finalize_export") => {
                let outputs = safe_output_refs(&result)?;
                verify_task_artifact(run_id, task_id, "export", &outputs)?;
                let export = result.get("export").ok_or("parallel_export_invalid")?;
                let track = export["subtitle_track"]
                    .as_str()
                    .filter(|s| s.len() <= 262_144)
                    .ok_or("parallel_export_invalid")?;
                let subtitle_source = export["subtitle_source"]
                    .as_str()
                    .filter(|s| matches!(*s, "embedded" | "omitted"))
                    .ok_or("parallel_export_invalid")?;
                if (subtitle_source == "embedded") != track.contains("-->")
                    || (subtitle_source == "embedded" && (track.starts_with("WEBVTT") || !track.contains(',')))
                {
                    return Err("parallel_export_invalid".to_owned());
                }
                let audio_source = export["audio_source"]
                    .as_str()
                    .filter(|s| matches!(*s, "rendered" | "silent_fallback"))
                    .ok_or("parallel_export_invalid")?;
                let audio_status = export["audio_status"]
                    .as_str()
                    .filter(|s| {
                        matches!(*s, "reviewed" | "not_requested" | "unavailable" | "missing")
                    })
                    .ok_or("parallel_export_invalid")?;
                let audio_score = export["audio_score"].as_u64().filter(|n| *n <= 100);
                let subtitle_score = export["subtitle_score"].as_u64().filter(|n| *n <= 100);
                let speech_status = export["speech_status"].as_str().filter(|s| matches!(*s,
                    "verified" | "timing_mismatch" | "mismatch" | "duplicate" | "extraneous" | "unavailable" | "not_requested"))
                    .ok_or("parallel_export_invalid")?;
                let plan_ref = &task["plan_ref"];
                let plan = get_plan(
                    plan_ref["plan_id"]
                        .as_str()
                        .ok_or("parallel_export_invalid")?,
                    plan_ref["plan_version"]
                        .as_u64()
                        .ok_or("parallel_export_invalid")?,
                )?;
                let brief_ref = &plan["shared_components"]["brief_ref"];
                let brief = get_asset(
                    brief_ref["asset_id"]
                        .as_str()
                        .ok_or("parallel_export_invalid")?,
                    brief_ref["content_hash"]
                        .as_str()
                        .ok_or("parallel_export_invalid")?,
                )?;
                let manifest = &brief["content"]["project"]["manifest"];
                if subtitle_source == "embedded"
                    && (manifest["subtitles_requested"].as_bool() != Some(true)
                        || manifest["character_video"].as_bool() == Some(true))
                {
                    return Err("parallel_export_unrequested_subtitles".to_owned());
                }
                let audio_requested = [
                    "narration_requested",
                    "ambience_requested",
                    "lip_synced_requested",
                ]
                .iter()
                .any(|key| manifest[*key].as_bool() == Some(true))
                    || manifest["story_plan"]["dialogues"]
                        .as_array()
                        .is_some_and(|rows| !rows.is_empty());
                normalized["output_refs"] = json!(outputs);
                normalized["export"] = json!({"subtitle_track":track,"subtitle_source":subtitle_source,
                    "audio_source":audio_source,"audio_status":audio_status,"audio_score":audio_score,"audio_requested":audio_requested,
                    "soundscape":export["soundscape"],"pixel_text_check":export["pixel_text_check"],
                    "subtitle_score":subtitle_score,"speech_status":speech_status});
                let snapshot = &brief["content"]["project"];
                let review_ref = &plan["review_policy_ref"];
                let review_policy = get_asset(
                    review_ref["asset_id"]
                        .as_str()
                        .ok_or("parallel_export_invalid")?,
                    review_ref["content_hash"]
                        .as_str()
                        .ok_or("parallel_export_invalid")?,
                )?;
                normalized["generation_snapshot"] = json!({"prompt":snapshot["prompt"],
                    "target_duration":snapshot["target_duration"],"aspect_ratio":snapshot["aspect_ratio"],
                    "frame_rate":snapshot["frame_rate"],"manifest":snapshot["manifest"],"plan_ref":plan_ref,
                    "comparison_fingerprint":snapshot["comparison_fingerprint"],"model_id":"ltx25_mlx_q8",
                    "review_policy":review_policy["content"]});
                normalized["project_id"] = plan["project_id"].clone();
                let policy_ref = &plan["output_policy_ref"];
                let policy = get_asset(
                    policy_ref["asset_id"]
                        .as_str()
                        .ok_or("parallel_export_invalid")?,
                    policy_ref["content_hash"]
                        .as_str()
                        .ok_or("parallel_export_invalid")?,
                )?;
                let directory = policy["content"]["directory"]
                    .as_str()
                    .ok_or("parallel_export_invalid")?;
                normalized["generation_snapshot"]["scene_execution"] =
                    policy["content"]["scene_execution"]["mode"].clone();
                let (published, created) = publish_export(
                    run_id,
                    task_id,
                    lease_id,
                    lease_token,
                    directory,
                    outputs[0]["content_hash"]
                        .as_str()
                        .ok_or("parallel_export_invalid")?,
                )?;
                if created {
                    published_created = Some(published.clone());
                }
                normalized["export_path"] = json!(published.to_string_lossy());
            }
            _ => return Err("parallel_result_task_kind_unsupported".to_owned()),
        }
    } else {
        let error = result
            .get("error")
            .and_then(Value::as_object)
            .ok_or("parallel_result_error_invalid")?;
        let code = error
            .get("code")
            .and_then(Value::as_str)
            .filter(|code| !code.trim().is_empty() && code.len() <= 100)
            .ok_or("parallel_result_error_invalid")?;
        let retryable = error
            .get("retryable")
            .and_then(Value::as_bool)
            .ok_or("parallel_result_error_invalid")?;
        normalized["error"] = json!({"code":code,"retryable":retryable});
    }
    if let Some(resources) = result.get("resource_usage") {
        let resources = resources
            .as_object()
            .ok_or("parallel_result_resources_invalid")?;
        let mut safe_resources = serde_json::Map::new();
        for key in ["cpu_seconds", "peak_memory_bytes", "gpu_memory_bytes"] {
            if let Some(value) = resources.get(key) {
                let number = value
                    .as_f64()
                    .filter(|number| number.is_finite() && *number >= 0.0)
                    .ok_or("parallel_result_resources_invalid")?;
                safe_resources.insert(key.to_owned(), json!(number));
            }
        }
        normalized["resource_usage"] = Value::Object(safe_resources);
    }
    let accepted = crate::storage::video_operation(
        "parallel_task_accept_result",
        &json!({"run_id":run_id,"task_id":task_id,"status":task_status,"result":normalized,
            "lease_id":lease_id,"lease_token":lease_token}),
    );
    if accepted.is_err() {
        if let Some(path) = published_created {
            let _ = fs::remove_file(path);
        }
    }
    accepted
}

fn publish_export(
    run_id: &str,
    task_id: &str,
    lease_id: &str,
    token: &str,
    directory: &str,
    expected_hash: &str,
) -> Result<(PathBuf, bool), String> {
    let directory = PathBuf::from(directory);
    if !directory.is_absolute() || !directory.is_dir() {
        return Err("parallel_export_directory_unavailable".to_owned());
    }
    let directory =
        fs::canonicalize(directory).map_err(|_| "parallel_export_directory_unavailable")?;
    let destination = directory.join(format!("export-{run_id}.mp4"));
    if let Ok(metadata) = fs::symlink_metadata(&destination) {
        if !metadata.is_file() || hash_artifact(&destination)? != expected_hash {
            return Err("parallel_export_destination_exists".to_owned());
        }
        return Ok((destination, false));
    }
    crate::storage::video_operation(
        "parallel_task_lease_context",
        &json!({
            "run_id":run_id,"task_id":task_id,"lease_id":lease_id,"token":token
        }),
    )?;
    let source = crate::storage::data_root()?.join(format!(
        "parallel-video/runs/{run_id}/{task_id}/export-{run_id}.mp4"
    ));
    let staging = directory.join(format!(".tara-{}.partial", Uuid::new_v4().simple()));
    let copied = (|| -> Result<(), String> {
        let mut input = fs::File::open(source).map_err(|_| "parallel_export_copy_failed")?;
        let mut output = fs::OpenOptions::new()
            .write(true)
            .create_new(true)
            .open(&staging)
            .map_err(|_| "parallel_export_copy_failed")?;
        std::io::copy(&mut input, &mut output).map_err(|_| "parallel_export_copy_failed")?;
        output
            .sync_all()
            .map_err(|_| "parallel_export_copy_failed")?;
        if hash_artifact(&staging)? != expected_hash {
            return Err("parallel_artifact_hash_mismatch".to_owned());
        }
        if fs::hard_link(&staging, &destination).is_err() {
            // Some external volumes do not support hard links. Reserve the
            // destination without replacing any existing file.
            let mut target = fs::OpenOptions::new()
                .write(true)
                .create_new(true)
                .open(&destination)
                .map_err(|_| "parallel_export_copy_failed")?;
            let result = (|| -> Result<(), String> {
                let mut staged =
                    fs::File::open(&staging).map_err(|_| "parallel_export_copy_failed")?;
                std::io::copy(&mut staged, &mut target)
                    .map_err(|_| "parallel_export_copy_failed")?;
                target
                    .sync_all()
                    .map_err(|_| "parallel_export_copy_failed")?;
                if hash_artifact(&destination)? != expected_hash {
                    return Err("parallel_artifact_hash_mismatch".to_owned());
                }
                Ok(())
            })();
            if result.is_err() {
                let _ = fs::remove_file(&destination);
            }
            result?;
        }
        Ok(())
    })();
    let _ = fs::remove_file(staging);
    copied?;
    Ok((destination, true))
}

fn bounded_score(value: Option<&Value>) -> Result<u64, String> {
    value
        .and_then(Value::as_u64)
        .filter(|score| *score <= 100)
        .ok_or_else(|| "parallel_result_review_invalid".to_owned())
}

fn verify_task_artifact(
    run_id: &str,
    task_id: &str,
    stem: &str,
    outputs: &[Value],
) -> Result<(), String> {
    if outputs.len() != 1 || outputs[0]["asset_id"] != format!("{stem}:{run_id}:{task_id}") {
        return Err("parallel_result_outputs_invalid".to_owned());
    }
    let root = crate::storage::data_root()?.join("parallel-video/runs");
    let filename = if stem == "export" {
        format!("export-{run_id}.mp4")
    } else if stem == "reviewed" {
        "reviewed.mp4".to_owned()
    } else {
        "candidate.mp4".to_owned()
    };
    let path = root.join(run_id).join(task_id).join(filename);
    let canonical_root = fs::canonicalize(&root).map_err(|_| "parallel_artifact_missing")?;
    let canonical_path = fs::canonicalize(path).map_err(|_| "parallel_artifact_missing")?;
    if !canonical_path.starts_with(canonical_root)
        || outputs[0]["content_hash"].as_str() != Some(hash_artifact(&canonical_path)?.as_str())
    {
        return Err("parallel_artifact_hash_mismatch".to_owned());
    }
    Ok(())
}

fn safe_output_refs(result: &Value) -> Result<Vec<Value>, String> {
    let outputs = result
        .get("output_refs")
        .and_then(Value::as_array)
        .filter(|outputs| !outputs.is_empty())
        .ok_or("parallel_result_outputs_invalid")?;
    if outputs.len() > 100 {
        return Err("parallel_result_outputs_invalid".to_owned());
    }
    let mut safe = Vec::with_capacity(outputs.len());
    for output in outputs {
        validate_asset_ref(output, "parallel_result_outputs_invalid")?;
        safe.push(json!({"asset_id":output["asset_id"],"content_hash":output["content_hash"]}));
    }
    Ok(safe)
}

fn validate_id(id: &str) -> Result<(), String> {
    if id.len() == 32 && id.bytes().all(|byte| byte.is_ascii_hexdigit()) {
        Ok(())
    } else {
        Err("parallel_run_not_found".to_owned())
    }
}

fn event(run_id: &str, sequence: u64, event_type: &str, timestamp: u64, metadata: Value) -> Value {
    json!({
        "schema_version": 1,
        "run_id": run_id,
        "sequence": sequence,
        "event_type": event_type,
        "timestamp_unix_seconds": timestamp,
        "metadata": metadata
    })
}

fn chrono_like_timestamp() -> u64 {
    unix_seconds()
}

fn unix_seconds() -> u64 {
    SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .unwrap_or_default()
        .as_secs()
}
