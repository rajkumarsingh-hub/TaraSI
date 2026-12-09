//! Rust-owned SQLCipher connections and OS-backed database keys.
//!
//! The Python worker must not receive this key or open these files. In Tauri
//! mode, all database calls use typed broker operations implemented here.

use fs2::FileExt;
use getrandom::getrandom;
#[cfg(not(target_os = "macos"))]
use keyring::Entry;
use pbkdf2::pbkdf2_hmac;
use rusqlite::{params, Connection, OpenFlags, OptionalExtension};
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::{
    collections::HashMap,
    sync::{Mutex, OnceLock},
};
use std::{
    fs,
    path::{Path, PathBuf},
    time::Duration,
};
use subtle::ConstantTimeEq;

const KEY_SERVICE: &str = "com.tara.desktop.database";

#[cfg(target_os = "macos")]
fn read_secure_credential(account: &str) -> Result<Option<String>, String> {
    match security_framework::passwords::get_generic_password(KEY_SERVICE, account) {
        Ok(bytes) => String::from_utf8(bytes)
            .map(Some)
            .map_err(|_| "invalid_database_key_in_secure_store".to_owned()),
        // errSecItemNotFound: preserve the existing stable-key recovery rule.
        Err(error) if error.code() == -25300 => Ok(None),
        Err(error) => {
            eprintln!("Tara Keychain credential read failed for {account}: {error}");
            Err("secure_credential_store_unavailable".to_owned())
        }
    }
}

#[cfg(not(target_os = "macos"))]
fn read_secure_credential(account: &str) -> Result<Option<String>, String> {
    let entry = Entry::new(KEY_SERVICE, account).map_err(|error| {
        eprintln!("Tara credential entry setup failed for {account}: {error}");
        "secure_credential_store_unavailable".to_owned()
    })?;
    match entry.get_password() {
        Ok(value) => Ok(Some(value)),
        Err(keyring::Error::NoEntry) => Ok(None),
        Err(error) => {
            eprintln!("Tara credential read failed for {account}: {error}");
            Err("secure_credential_store_unavailable".to_owned())
        }
    }
}

#[cfg(target_os = "macos")]
fn write_secure_credential(account: &str, value: &str) -> Result<(), String> {
    security_framework::passwords::set_generic_password(KEY_SERVICE, account, value.as_bytes())
        .map_err(|error| {
            eprintln!("Tara Keychain credential write failed for {account}: {error}");
            "secure_credential_store_unavailable".to_owned()
        })
}

#[cfg(not(target_os = "macos"))]
fn write_secure_credential(account: &str, value: &str) -> Result<(), String> {
    let entry = Entry::new(KEY_SERVICE, account).map_err(|error| {
        eprintln!("Tara credential entry setup failed for {account}: {error}");
        "secure_credential_store_unavailable".to_owned()
    })?;
    entry.set_password(value).map_err(|error| {
        eprintln!("Tara credential write failed for {account}: {error}");
        "secure_credential_store_unavailable".to_owned()
    })
}

static DATABASE_KEY_CACHE: OnceLock<Mutex<HashMap<&'static str, String>>> = OnceLock::new();

fn data_root() -> Result<PathBuf, String> {
    if let Some(path) = std::env::var_os("TARA_DATA_DIR") {
        return Ok(PathBuf::from(path));
    }
    dirs::home_dir()
        .map(|home| home.join(".tara"))
        .ok_or_else(|| "data_directory_unavailable".to_owned())
}

#[derive(Clone, Copy, Debug)]
pub(crate) enum Database {
    Memory,
    VideoProjects,
    MediaLibrary,
    #[cfg(test)]
    MigrationTest,
}

pub(crate) fn media_operation(operation: &str, payload: &Value) -> Result<Value, String> {
    let data_root = data_root()?;
    let plaintext = data_root.join("media-library/library.sqlite3");
    let encrypted = data_root.join("secure/media-library/library.sqlite3");
    let recovery = data_root.join("backups/step7/media-library.library.sqlite3");

    if !matches!(
        operation,
        "initialize"
            | "add"
            | "list"
            | "rename"
            | "move_to_bin"
            | "restore"
            | "get"
            | "delete_permanently"
    ) {
        return Err("unsupported_storage_operation".to_owned());
    }
    if operation == "initialize" && has_sqlite_artifacts(&plaintext) {
        migrate_plaintext_database(&plaintext, &encrypted, &recovery, Database::MediaLibrary)?;
    }

    let db = open_encrypted(&encrypted, Database::MediaLibrary)?;
    db.execute_batch(
        "CREATE TABLE IF NOT EXISTS media (
            id TEXT PRIMARY KEY, kind TEXT NOT NULL, source TEXT NOT NULL,
            filename TEXT NOT NULL, mime_type TEXT NOT NULL, file_name TEXT NOT NULL,
            thumbnail_name TEXT NOT NULL DEFAULT '', width INTEGER, height INTEGER,
            aspect_ratio TEXT NOT NULL DEFAULT '16:9', created_at REAL NOT NULL,
            deleted_at REAL
        );",
    )
    .map_err(|_| "media_database_schema_failed".to_owned())?;
    let has_deleted_at: bool = db
        .prepare("PRAGMA table_info(media)")
        .and_then(|mut statement| {
            statement
                .query_map([], |row| row.get::<_, String>(1))?
                .collect::<Result<Vec<_>, _>>()
        })
        .map_err(|_| "media_database_schema_failed".to_owned())?
        .iter()
        .any(|column| column == "deleted_at");
    if !has_deleted_at {
        db.execute("ALTER TABLE media ADD COLUMN deleted_at REAL", [])
            .map_err(|_| "media_database_schema_failed".to_owned())?;
    }

    match operation {
        "initialize" => Ok(json!({"ok": true})),
        "add" => {
            let id = media_id(payload)?;
            let kind = required_string(payload, "kind", 8)?;
            let source = required_string(payload, "source", 16)?;
            let filename = required_string(payload, "filename", 240)?;
            let mime_type = required_string(payload, "mime_type", 128)?;
            let file_name = required_string(payload, "file_name", 260)?;
            let thumbnail_name = required_string(payload, "thumbnail_name", 80)?;
            let width = payload.get("width").and_then(Value::as_i64);
            let height = payload.get("height").and_then(Value::as_i64);
            let aspect_ratio = required_string(payload, "aspect_ratio", 16)?;
            let created_at = payload
                .get("created_at")
                .and_then(Value::as_f64)
                .ok_or("invalid_request")?;
            if !matches!(kind, "image" | "video")
                || !matches!(source, "uploaded" | "generated")
                || !safe_media_filename(&filename)
                || !safe_media_filename(&file_name)
                || Path::new(file_name)
                    .file_stem()
                    .and_then(|stem| stem.to_str())
                    != Some(id.as_str())
                || (!thumbnail_name.is_empty()
                    && !valid_media_token(&thumbnail_name.trim_end_matches(".jpg")))
            {
                return Err("invalid_request".to_owned());
            }
            db.execute(
                "INSERT INTO media VALUES (?1,?2,?3,?4,?5,?6,?7,?8,?9,?10,?11,NULL)",
                params![
                    id,
                    kind,
                    source,
                    filename,
                    mime_type,
                    file_name,
                    thumbnail_name,
                    width,
                    height,
                    aspect_ratio,
                    created_at
                ],
            )
            .map_err(|_| "media_record_write_failed".to_owned())?;
            Ok(json!({"ok": true, "media": media_row(&db, &id)?.ok_or("media_not_found")?}))
        }
        "list" => {
            let kind = required_string(payload, "kind", 8)?;
            let sql = if kind == "bin" {
                "SELECT id,kind,source,filename,mime_type,file_name,thumbnail_name,width,height,aspect_ratio,created_at,deleted_at FROM media WHERE deleted_at IS NOT NULL ORDER BY deleted_at DESC"
            } else if matches!(kind, "image" | "video") {
                "SELECT id,kind,source,filename,mime_type,file_name,thumbnail_name,width,height,aspect_ratio,created_at,deleted_at FROM media WHERE kind=?1 AND deleted_at IS NULL ORDER BY rowid ASC"
            } else {
                return Err("invalid_request".to_owned());
            };
            let rows = if kind == "bin" {
                let mut statement = db.prepare(sql).map_err(|_| "media_database_read_failed")?;
                let rows = statement
                    .query_map([], media_row_value)
                    .map_err(|_| "media_database_read_failed")?;
                rows.collect::<Result<Vec<_>, _>>()
                    .map_err(|_| "media_database_read_failed")?
            } else {
                let mut statement = db.prepare(sql).map_err(|_| "media_database_read_failed")?;
                let rows = statement
                    .query_map([kind], media_row_value)
                    .map_err(|_| "media_database_read_failed")?;
                rows.collect::<Result<Vec<_>, _>>()
                    .map_err(|_| "media_database_read_failed")?
            };
            if kind == "bin" {
                Ok(json!({"ok": true, "items": rows}))
            } else {
                Ok(json!({"ok": true, "items": rows}))
            }
        }
        "rename" => {
            let id = media_id(payload)?;
            let filename = required_string(payload, "filename", 240)?;
            let old = media_row(&db, &id)?.ok_or("media_not_found")?;
            if !safe_media_filename(&filename)
                || old.get("deleted_at").is_some_and(|value| !value.is_null())
                || Path::new(&filename).extension()
                    != Path::new(old["filename"].as_str().unwrap_or("")).extension()
            {
                return Err("invalid_request".to_owned());
            }
            db.execute(
                "UPDATE media SET filename=?1 WHERE id=?2",
                params![filename, id],
            )
            .map_err(|_| "media_record_write_failed")?;
            Ok(json!({"ok":true,"media":media_row(&db,&id)?.ok_or("media_not_found")?}))
        }
        "move_to_bin" | "restore" => {
            let id = media_id(payload)?;
            let changed = if operation == "move_to_bin" {
                db.execute(
                    "UPDATE media SET deleted_at=?1 WHERE id=?2 AND deleted_at IS NULL",
                    params![
                        payload
                            .get("deleted_at")
                            .and_then(Value::as_f64)
                            .unwrap_or(0.0),
                        id
                    ],
                )
            } else {
                db.execute(
                    "UPDATE media SET deleted_at=NULL WHERE id=?1 AND deleted_at IS NOT NULL",
                    [&id],
                )
            }
            .map_err(|_| "media_record_write_failed")?;
            if changed != 1 {
                return Err("media_not_found".to_owned());
            }
            if operation == "move_to_bin" {
                Ok(json!({"ok":true,"moved":true,"id":id}))
            } else {
                Ok(json!({"ok":true,"media":media_row(&db,&id)?.ok_or("media_not_found")?}))
            }
        }
        "get" | "delete_permanently" => {
            let id = media_id(payload)?;
            let row = media_row(&db, &id)?;
            if operation == "get" {
                return Ok(json!({"ok":true,"media":row}));
            }
            let row = row.ok_or("media_not_found")?;
            if row.get("deleted_at").is_none_or(Value::is_null) {
                return Err("media_must_be_in_bin".to_owned());
            }
            db.execute("DELETE FROM media WHERE id=?1", [&id])
                .map_err(|_| "media_record_write_failed")?;
            Ok(
                json!({"ok":true,"deleted":true,"id":id,"file_name":row["file_name"],"thumbnail_name":row["thumbnail_name"]}),
            )
        }
        _ => Err("unsupported_storage_operation".to_owned()),
    }
}

pub(crate) fn video_operation(operation: &str, payload: &Value) -> Result<Value, String> {
    let data_root = data_root()?;
    let plaintext = data_root.join("video-projects.sqlite");
    let encrypted = data_root.join("secure/video-projects.sqlite");
    let recovery = data_root.join("backups/step7/video-projects.sqlite");
    if !matches!(
        operation,
        "initialize"
            | "create"
            | "update"
            | "delete"
            | "get"
            | "list"
            | "set_status"
            | "update_manifest"
    ) {
        return Err("unsupported_storage_operation".to_owned());
    }
    if operation == "initialize" && has_sqlite_artifacts(&plaintext) {
        migrate_plaintext_database(&plaintext, &encrypted, &recovery, Database::VideoProjects)?;
    }
    let db = open_encrypted(&encrypted, Database::VideoProjects)?;
    db.execute_batch(
        "CREATE TABLE IF NOT EXISTS video_projects (
            id TEXT PRIMARY KEY, title TEXT NOT NULL, mode TEXT NOT NULL,
            prompt TEXT NOT NULL, target_duration REAL NOT NULL,
            aspect_ratio TEXT NOT NULL, frame_rate INTEGER NOT NULL,
            output_path TEXT NOT NULL, status TEXT NOT NULL,
            manifest TEXT NOT NULL, created_at REAL NOT NULL, updated_at REAL NOT NULL
        );",
    )
    .map_err(|_| "video_database_schema_failed".to_owned())?;
    match operation {
        "initialize" => Ok(json!({"ok":true,"fts_available":has_fts(&db)})),
        "create" => {
            let values = video_values(payload)?;
            db.execute(
                "INSERT INTO video_projects VALUES (?1,?2,?3,?4,?5,?6,?7,?8,'draft',?9,?10,?11)",
                params![
                    values.0, values.1, values.2, values.3, values.4, values.5, values.6, values.7,
                    values.8, values.9, values.10
                ],
            )
            .map_err(|_| "video_project_write_failed".to_owned())?;
            Ok(json!({"ok":true,"project":video_row(&db,&values.0)?}))
        }
        "update" => {
            let values = video_values(payload)?;
            let changed = db.execute("UPDATE video_projects SET title=?1,mode=?2,prompt=?3,target_duration=?4,aspect_ratio=?5,frame_rate=?6,output_path=?7,manifest=?8,updated_at=?9 WHERE id=?10 AND status='draft'", params![values.1,values.2,values.3,values.4,values.5,values.6,values.7,values.8,values.10,values.0])
                .map_err(|_| "video_project_write_failed".to_owned())?;
            if changed != 1 {
                return Err("video_project_not_editable".to_owned());
            }
            Ok(json!({"ok":true,"project":video_row(&db,&values.0)?}))
        }
        "delete" => {
            let id = video_id(payload)?;
            let changed = db
                .execute(
                    "DELETE FROM video_projects WHERE id=?1 AND status IN ('draft','generated')",
                    [&id],
                )
                .map_err(|_| "video_project_write_failed")?;
            if changed != 1 {
                return Err("video_project_not_deletable".to_owned());
            }
            Ok(json!({"ok":true}))
        }
        "get" => {
            let id = video_id(payload)?;
            Ok(json!({"ok":true,"project":video_row(&db,&id)?}))
        }
        "list" => {
            let mut statement = db
                .prepare("SELECT id FROM video_projects ORDER BY updated_at DESC")
                .map_err(|_| "video_database_read_failed")?;
            let ids = statement
                .query_map([], |row| row.get::<_, String>(0))
                .map_err(|_| "video_database_read_failed")?
                .collect::<Result<Vec<_>, _>>()
                .map_err(|_| "video_database_read_failed")?;
            let mut projects = Vec::with_capacity(ids.len());
            for id in ids {
                if let Some(project) = video_row(&db, &id)? {
                    projects.push(project);
                }
            }
            Ok(json!({"ok":true,"projects":projects}))
        }
        "set_status" => {
            let id = video_id(payload)?;
            let status = required_string(payload, "status", 16)?;
            if !matches!(status, "draft" | "generating") {
                return Err("invalid_request".to_owned());
            }
            let changed = db.execute("UPDATE video_projects SET status=?1,updated_at=?2 WHERE id=?3 AND ((status='draft' AND ?1='generating') OR (status='generating' AND ?1='draft'))",params![status,payload.get("updated_at").and_then(Value::as_f64).ok_or("invalid_request")?,id]).map_err(|_|"video_project_write_failed")?;
            if changed != 1 {
                return Err("video_project_state_conflict".to_owned());
            }
            Ok(json!({"ok":true,"project":video_row(&db,&id)?}))
        }
        "update_manifest" => {
            let id = video_id(payload)?;
            let manifest = payload
                .get("manifest")
                .filter(|value| value.is_object())
                .ok_or("invalid_request")?;
            let manifest = serde_json::to_string(manifest).map_err(|_| "invalid_request")?;
            let status = required_string(payload, "status", 16)?;
            if !matches!(status, "draft" | "generated" | "generating") {
                return Err("invalid_request".to_owned());
            }
            let changed = db
                .execute(
                    "UPDATE video_projects SET manifest=?1,status=?2,updated_at=?3 WHERE id=?4",
                    params![
                        manifest,
                        status,
                        payload
                            .get("updated_at")
                            .and_then(Value::as_f64)
                            .ok_or("invalid_request")?,
                        id
                    ],
                )
                .map_err(|_| "video_project_write_failed")?;
            if changed != 1 {
                return Err("video_project_not_found".to_owned());
            }
            Ok(json!({"ok":true,"project":video_row(&db,&id)?}))
        }
        _ => Err("unsupported_storage_operation".to_owned()),
    }
}

pub(crate) fn memory_operation(operation: &str, payload: &Value) -> Result<Value, String> {
    let data_root = data_root()?;
    let plaintext = data_root.join("memory.sqlite");
    let encrypted = data_root.join("secure/memory.sqlite");
    let recovery = data_root.join("backups/step7/memory.sqlite");
    if operation == "initialize" && has_sqlite_artifacts(&plaintext) {
        migrate_plaintext_database(&plaintext, &encrypted, &recovery, Database::Memory)?;
    }
    if operation == "initialize" {
        migrate_memory_backups(&data_root)?;
    }
    let db = open_encrypted(&encrypted, Database::Memory)?;
    ensure_memory_schema(&db, payload)?;
    match operation {
        "initialize" => Ok(json!({"ok":true})),
        "remember" => {
            let text = required_string(payload, "text", 100_000)?;
            let user = required_string(payload, "user_id", 128)?;
            let now = payload
                .get("created_at")
                .and_then(Value::as_f64)
                .ok_or("invalid_request")?;
            db.execute(
                "INSERT INTO teachings(text,created_at,user_id) VALUES(?1,?2,?3)",
                params![text, now, user],
            )
            .map_err(|_| "memory_write_failed")?;
            let id = db.last_insert_rowid();
            if has_fts(&db) {
                db.execute(
                    "INSERT INTO memory_search(kind,item_id,searchable) VALUES('teaching',?1,?2)",
                    params![id.to_string(), text],
                )
                .map_err(|_| "memory_search_index_failed")?;
            }
            Ok(json!({"ok":true,"id":id}))
        }
        "update_teaching" | "delete_teaching" => {
            let id = payload
                .get("id")
                .and_then(Value::as_i64)
                .ok_or("invalid_request")?;
            let user = required_string(payload, "user_id", 128)?;
            db.execute_batch("BEGIN IMMEDIATE")
                .map_err(|_| "memory_write_failed")?;
            let result = if operation == "update_teaching" {
                let text = required_string(payload, "text", 100_000)?;
                db.execute(
                    "UPDATE teachings SET text=?1 WHERE id=?2 AND user_id=?3",
                    params![text, id, user],
                )
            } else {
                db.execute(
                    "DELETE FROM teachings WHERE id=?1 AND user_id=?2",
                    params![id, user],
                )
            }
            .map_err(|_| "memory_write_failed")?;
            if result == 1 && has_fts(&db) {
                db.execute(
                    "DELETE FROM memory_search WHERE kind='teaching' AND item_id=?1",
                    [id.to_string()],
                )
                .map_err(|_| "memory_search_index_failed")?;
                if operation == "update_teaching" {
                    db.execute("INSERT INTO memory_search(kind,item_id,searchable) VALUES('teaching',?1,?2)",params![id.to_string(),required_string(payload,"text",100_000)?]).map_err(|_|"memory_search_index_failed")?;
                }
            }
            db.execute_batch("COMMIT")
                .map_err(|_| "memory_write_failed")?;
            Ok(json!({"ok":true,"changed":result == 1}))
        }
        "move_default_user_data" => {
            let user = required_string(payload, "user_id", 128)?;
            for table in ["teachings", "episodes", "conversations"] {
                db.execute(
                    &format!("UPDATE {table} SET user_id=?1 WHERE user_id='default'"),
                    [user],
                )
                .map_err(|_| "memory_write_failed")?;
            }
            Ok(json!({"ok":true}))
        }
        "teachings" | "teaching_entries" => {
            let user = required_string(payload, "user_id", 128)?;
            let limit = payload
                .get("limit")
                .and_then(Value::as_i64)
                .unwrap_or(40)
                .clamp(1, 500);
            let mut statement = db
                .prepare("SELECT id,text FROM teachings WHERE user_id=?1 ORDER BY id DESC LIMIT ?2")
                .map_err(|_| "memory_read_failed")?;
            let rows = statement
                .query_map(params![user, limit], |row| {
                    Ok(json!({"id":row.get::<_,i64>(0)?,"text":row.get::<_,String>(1)?}))
                })
                .map_err(|_| "memory_read_failed")?
                .collect::<Result<Vec<_>, _>>()
                .map_err(|_| "memory_read_failed")?;
            Ok(json!({"ok":true,"items":rows.into_iter().rev().collect::<Vec<_>>()}))
        }
        "set_approval" => {
            let key = required_string(payload, "approval_key", 256)?;
            let label = required_string(payload, "label", 512)?;
            let enabled = payload
                .get("enabled")
                .and_then(Value::as_bool)
                .ok_or("invalid_request")?;
            let now = payload
                .get("updated_at")
                .and_then(Value::as_f64)
                .ok_or("invalid_request")?;
            db.execute("INSERT INTO approvals(approval_key,label,enabled,created_at,updated_at) VALUES(?1,?2,?3,?4,?4) ON CONFLICT(approval_key) DO UPDATE SET label=excluded.label,enabled=excluded.enabled,updated_at=excluded.updated_at",params![key,label,enabled as i64,now]).map_err(|_|"memory_write_failed")?;
            Ok(json!({"ok":true}))
        }
        "approval_enabled" | "approval_exists" => {
            let key = required_string(payload, "approval_key", 256)?;
            let value: Option<i64> = db
                .query_row(
                    "SELECT enabled FROM approvals WHERE approval_key=?1",
                    [key],
                    |row| row.get(0),
                )
                .optional()
                .map_err(|_| "memory_read_failed")?;
            if operation == "approval_exists" {
                Ok(json!({"ok":true,"value":value.is_some()}))
            } else {
                Ok(json!({"ok":true,"value":value.unwrap_or(0) != 0}))
            }
        }
        "approvals" => {
            let mut statement = db.prepare("SELECT approval_key,label,enabled,created_at,updated_at FROM approvals ORDER BY created_at DESC").map_err(|_|"memory_read_failed")?;
            let items = statement.query_map([],|row|Ok(json!({"key":row.get::<_,String>(0)?,"label":row.get::<_,String>(1)?,"enabled":row.get::<_,i64>(2)? != 0,"created_at":row.get::<_,f64>(3)?,"updated_at":row.get::<_,f64>(4)?}))).map_err(|_|"memory_read_failed")?.collect::<Result<Vec<_>,_>>().map_err(|_|"memory_read_failed")?;
            Ok(json!({"ok":true,"items":items}))
        }
        "set_skill_enabled" | "skill_enabled" => {
            let id = required_string(payload, "skill_id", 128)?;
            if operation == "skill_enabled" {
                let value: Option<i64> = db
                    .query_row("SELECT enabled FROM skills WHERE id=?1", [id], |row| {
                        row.get(0)
                    })
                    .optional()
                    .map_err(|_| "memory_read_failed")?;
                Ok(json!({"ok":true,"value":value.unwrap_or(0) != 0}))
            } else {
                let enabled = payload
                    .get("enabled")
                    .and_then(Value::as_bool)
                    .ok_or("invalid_request")?;
                let changed = db
                    .execute(
                        "UPDATE skills SET enabled=?1 WHERE id=?2",
                        params![enabled as i64, id],
                    )
                    .map_err(|_| "memory_write_failed")?;
                if changed != 1 {
                    return Err("skill_not_found".to_owned());
                }
                Ok(json!({"ok":true}))
            }
        }
        "skills" => {
            let enabled_only = payload
                .get("enabled_only")
                .and_then(Value::as_bool)
                .unwrap_or(false);
            let include_instructions = payload
                .get("include_instructions")
                .and_then(Value::as_bool)
                .unwrap_or(false);
            let sql = if enabled_only {
                "SELECT id,name,description,instructions,source,enabled,built_in,created_at FROM skills WHERE enabled=1 ORDER BY built_in DESC,name COLLATE NOCASE"
            } else {
                "SELECT id,name,description,instructions,source,enabled,built_in,created_at FROM skills ORDER BY built_in DESC,name COLLATE NOCASE"
            };
            let mut statement = db.prepare(sql).map_err(|_| "memory_read_failed")?;
            let mut items = statement.query_map([],|row| Ok(json!({"id":row.get::<_,String>(0)?,"name":row.get::<_,String>(1)?,"description":row.get::<_,String>(2)?,"instructions":row.get::<_,String>(3)?,"source":row.get::<_,String>(4)?,"enabled":row.get::<_,i64>(5)? != 0,"built_in":row.get::<_,i64>(6)? != 0,"created_at":row.get::<_,f64>(7)?}))).map_err(|_|"memory_read_failed")?.collect::<Result<Vec<_>,_>>().map_err(|_|"memory_read_failed")?;
            if !include_instructions {
                for item in &mut items {
                    item.as_object_mut()
                        .map(|object| object.remove("instructions"));
                }
            }
            Ok(json!({"ok":true,"items":items}))
        }
        "default_speaker_profile" => {
            let id: Option<String> = db
                .query_row(
                    "SELECT id FROM speaker_people WHERE is_primary=1 LIMIT 1",
                    [],
                    |row| row.get(0),
                )
                .optional()
                .map_err(|_| "memory_read_failed")?;
            Ok(json!({"ok":true,"profile":id.map(|id| speaker_profile(&db,&id)).transpose()?}))
        }
        "speaker_profile" => {
            let id = required_string(payload, "profile_id", 128)?;
            let exists: bool = db
                .query_row(
                    "SELECT EXISTS(SELECT 1 FROM speaker_people WHERE id=?1)",
                    [id],
                    |row| row.get(0),
                )
                .map_err(|_| "memory_read_failed")?;
            Ok(
                json!({"ok":true,"profile":if exists { Some(speaker_profile(&db,id)?) } else { None }}),
            )
        }
        "admin_row" => {
            let row: Option<(String,String,String,i64)> = db.query_row("SELECT profile_id,password_salt,password_hash,iterations FROM tara_admin WHERE id=1",[],|row|Ok((row.get(0)?,row.get(1)?,row.get(2)?,row.get(3)?))).optional().map_err(|_|"memory_read_failed")?;
            Ok(json!({"ok":true,"row":row}))
        }
        "speaker_profiles" => {
            let mut statement = db
                .prepare("SELECT id FROM speaker_people ORDER BY created_at,id")
                .map_err(|_| "memory_read_failed")?;
            let ids = statement
                .query_map([], |row| row.get::<_, String>(0))
                .map_err(|_| "memory_read_failed")?
                .collect::<Result<Vec<_>, _>>()
                .map_err(|_| "memory_read_failed")?;
            let profiles = ids
                .iter()
                .map(|id| speaker_profile(&db, id))
                .collect::<Result<Vec<_>, _>>()?;
            Ok(json!({"ok":true,"profiles":profiles}))
        }
        "primary_voice_profile" => {
            let row: (String,String,String,String,String,i64,f64,f64) = db.query_row("SELECT id,name,profile_type,source,engine_voice,protected,created_at,updated_at FROM voice_profiles WHERE id='user_primary'",[],|row|Ok((row.get(0)?,row.get(1)?,row.get(2)?,row.get(3)?,row.get(4)?,row.get(5)?,row.get(6)?,row.get(7)?))).map_err(|_|"memory_read_failed")?;
            let enrollment: Option<String> = db
                .query_row(
                    "SELECT embeddings FROM voice_enrollment WHERE id=1",
                    [],
                    |row| row.get(0),
                )
                .optional()
                .map_err(|_| "memory_read_failed")?;
            let embedding: String = db
                .query_row(
                    "SELECT embedding FROM voice_profiles WHERE id='user_primary'",
                    [],
                    |row| row.get(0),
                )
                .map_err(|_| "memory_read_failed")?;
            let count = enrollment
                .as_deref()
                .and_then(|raw| serde_json::from_str::<Vec<Value>>(raw).ok())
                .map(|items| items.len())
                .unwrap_or(0);
            Ok(
                json!({"ok":true,"profile":{"id":row.0,"name":row.1,"profile_type":row.2,"source":row.3,"engine_voice":row.4,"protected":row.5!=0,"created_at":row.6,"updated_at":row.7,"enrolled":!embedding.is_empty(),"sample_count":count}}),
            )
        }
        "voice_library" => {
            let mut statement = db.prepare("SELECT id,name,profile_type,source,engine_voice,protected,created_at,updated_at FROM voice_profiles WHERE profile_type='tts' ORDER BY name COLLATE NOCASE").map_err(|_|"memory_read_failed")?;
            let items = statement.query_map([],|row|Ok(json!({"id":row.get::<_,String>(0)?,"name":row.get::<_,String>(1)?,"profile_type":row.get::<_,String>(2)?,"source":row.get::<_,String>(3)?,"engine_voice":row.get::<_,String>(4)?,"protected":row.get::<_,i64>(5)? != 0,"created_at":row.get::<_,f64>(6)?,"updated_at":row.get::<_,f64>(7)?}))).map_err(|_|"memory_read_failed")?.collect::<Result<Vec<_>,_>>().map_err(|_|"memory_read_failed")?;
            Ok(json!({"ok":true,"items":items}))
        }
        "sync_tts_voices" => {
            let now = payload
                .get("updated_at")
                .and_then(Value::as_f64)
                .ok_or("invalid_request")?;
            for voice in payload
                .get("voices")
                .and_then(Value::as_array)
                .ok_or("invalid_request")?
            {
                let id = required_string(voice, "id", 256)?;
                let name = required_string(voice, "name", 256)?;
                let source = required_string(voice, "source", 256)?;
                db.execute("INSERT INTO voice_profiles(id,name,profile_type,source,engine_voice,embedding,protected,created_at,updated_at) VALUES(?1,?2,'tts',?3,?4,'',0,?5,?5) ON CONFLICT(id) DO UPDATE SET name=excluded.name,source=excluded.source,engine_voice=excluded.engine_voice,updated_at=excluded.updated_at",params![format!("macos:{id}"),name,source,id,now]).map_err(|_|"memory_write_failed")?;
            }
            Ok(json!({"ok":true}))
        }
        "begin_voice_enrollment" => {
            let embedding: String = db
                .query_row(
                    "SELECT embedding FROM voice_profiles WHERE id='user_primary'",
                    [],
                    |row| row.get(0),
                )
                .map_err(|_| "memory_read_failed")?;
            if !embedding.is_empty() {
                return Err("primary_voice_already_enrolled".to_owned());
            }
            let now = payload
                .get("updated_at")
                .and_then(Value::as_f64)
                .ok_or("invalid_request")?;
            db.execute("INSERT OR IGNORE INTO voice_enrollment(id,embeddings,updated_at) VALUES(1,'[]',?1)",[now]).map_err(|_|"memory_write_failed")?;
            Ok(json!({"ok":true}))
        }
        "add_voice_sample" => add_primary_voice_sample(&db, payload),
        "verify_primary_voice" => {
            let raw: String = db
                .query_row(
                    "SELECT embedding FROM voice_profiles WHERE id='user_primary'",
                    [],
                    |row| row.get(0),
                )
                .map_err(|_| "memory_read_failed")?;
            let actual = payload
                .get("embedding")
                .and_then(Value::as_array)
                .ok_or("invalid_request")?
                .iter()
                .map(|value| value.as_f64().ok_or("invalid_request"))
                .collect::<Result<Vec<_>, _>>()?;
            let threshold = payload
                .get("threshold")
                .and_then(Value::as_f64)
                .ok_or("invalid_request")?;
            if raw.is_empty() {
                return Ok(json!({"ok":true,"valid":true,"score":0.0}));
            }
            let enrolled: Vec<f64> =
                serde_json::from_str(&raw).map_err(|_| "memory_row_corrupt")?;
            if enrolled.len() != actual.len() {
                return Ok(json!({"ok":true,"valid":false,"score":0.0}));
            }
            let norm = actual
                .iter()
                .map(|value| value * value)
                .sum::<f64>()
                .sqrt()
                .max(1.0);
            let score = enrolled
                .iter()
                .zip(actual)
                .map(|(left, right)| left * (right / norm))
                .sum::<f64>();
            Ok(json!({"ok":true,"valid":score>=threshold,"score":score}))
        }
        "admin_status" => {
            let profile_id: Option<String> = db
                .query_row("SELECT profile_id FROM tara_admin WHERE id=1", [], |row| {
                    row.get(0)
                })
                .optional()
                .map_err(|_| "memory_read_failed")?;
            let profile = profile_id
                .as_deref()
                .map(|id| speaker_profile(&db, id))
                .transpose()?;
            Ok(
                json!({"ok":true,"configured":profile_id.is_some(),"profile_id":profile_id.unwrap_or_default(),"profile":profile}),
            )
        }
        "verify_admin_password" => {
            let password = payload
                .get("password")
                .and_then(Value::as_str)
                .ok_or("invalid_request")?;
            let row: Option<(String, String, i64)> = db
                .query_row(
                    "SELECT password_salt,password_hash,iterations FROM tara_admin WHERE id=1",
                    [],
                    |row| Ok((row.get(0)?, row.get(1)?, row.get(2)?)),
                )
                .optional()
                .map_err(|_| "memory_read_failed")?;
            Ok(
                json!({"ok":true,"valid":row.is_some_and(|row|verify_password(password,&row.0,&row.1,row.2))}),
            )
        }
        "begin_speaker_enrollment" => begin_speaker_enrollment(&db, payload),
        "complete_speaker_enrollment" => complete_speaker_enrollment(&db, payload),
        "rename_speaker_profile" => {
            let id = required_string(payload, "profile_id", 128)?;
            let name = required_string(payload, "name", 60)?;
            let changed = db
                .execute(
                    "UPDATE speaker_people SET name=?1 WHERE id=?2",
                    params![name, id],
                )
                .map_err(|_| "memory_write_failed")?;
            if changed != 1 {
                return Err("speaker_profile_not_found".to_owned());
            }
            Ok(json!({"ok":true,"profile":speaker_profile(&db,id)?}))
        }
        "cancel_speaker_enrollment" => {
            let id = required_string(payload, "profile_id", 128)?;
            let language = required_string(payload, "language", 16)?;
            db.execute(
                "DELETE FROM speaker_enrollment_sessions WHERE profile_id=?1 AND language=?2",
                params![id, language],
            )
            .map_err(|_| "memory_write_failed")?;
            db.execute(
                "DELETE FROM speaker_embeddings WHERE profile_id=?1 AND language=?2",
                params![id, language],
            )
            .map_err(|_| "memory_write_failed")?;
            if payload
                .get("discard_profile")
                .and_then(Value::as_bool)
                .unwrap_or(false)
            {
                db.execute("DELETE FROM speaker_people WHERE id=?1 AND NOT EXISTS(SELECT 1 FROM tara_admin WHERE profile_id=?1)",[id]).map_err(|_|"memory_write_failed")?;
            }
            Ok(json!({"ok":true}))
        }
        "delete_speaker_profile" => {
            let id = required_string(payload, "profile_id", 128)?;
            if speaker_profile(&db, id).is_err() {
                return Err("speaker_profile_not_found".to_owned());
            }
            db.execute("DELETE FROM speaker_embeddings WHERE profile_id=?1", [id])
                .map_err(|_| "memory_write_failed")?;
            db.execute(
                "DELETE FROM speaker_enrollment_sessions WHERE profile_id=?1",
                [id],
            )
            .map_err(|_| "memory_write_failed")?;
            db.execute("DELETE FROM tara_admin WHERE profile_id=?1", [id])
                .map_err(|_| "memory_write_failed")?;
            db.execute("DELETE FROM speaker_people WHERE id=?1", [id])
                .map_err(|_| "memory_write_failed")?;
            let has_primary: bool = db
                .query_row(
                    "SELECT EXISTS(SELECT 1 FROM speaker_people WHERE is_primary=1)",
                    [],
                    |row| row.get(0),
                )
                .map_err(|_| "memory_read_failed")?;
            if !has_primary {
                let replacement: Option<String> = db.query_row("SELECT p.id FROM speaker_people p WHERE EXISTS(SELECT 1 FROM speaker_embeddings e WHERE e.profile_id=p.id) ORDER BY p.created_at LIMIT 1",[],|row|row.get(0)).optional().map_err(|_|"memory_read_failed")?;
                if let Some(replacement) = replacement {
                    db.execute(
                        "UPDATE speaker_people SET is_primary=1 WHERE id=?1",
                        [replacement],
                    )
                    .map_err(|_| "memory_write_failed")?;
                }
            }
            Ok(json!({"ok":true}))
        }
        "delete_speaker_enrollment" => delete_speaker_enrollment(&db, payload),
        "add_speaker_sample" => add_speaker_sample(&db, payload),
        "identify_speaker" => identify_speaker(&db, payload),
        "set_primary_speaker" | "transfer_admin" => set_speaker_admin(&db, payload, operation),
        "set_speaker_language" => {
            let id = required_string(payload, "profile_id", 128)?;
            let language = required_string(payload, "language", 16)?;
            let completed: i64 = db
                .query_row(
                    "SELECT count(*) FROM speaker_embeddings WHERE profile_id=?1 AND language=?2",
                    params![id, language],
                    |row| row.get(0),
                )
                .map_err(|_| "memory_read_failed")?;
            if completed < 3 {
                return Err("speaker_language_not_enrolled".to_owned());
            }
            db.execute(
                "UPDATE speaker_people SET active_language=?1 WHERE id=?2",
                params![language, id],
            )
            .map_err(|_| "memory_write_failed")?;
            Ok(json!({"ok":true,"profile":speaker_profile(&db,id)?}))
        }
        "export_speaker_profile" | "export_speaker_enrollment" => {
            export_speaker_data(&db, payload, operation)
        }
        "add_skill" => {
            let name = required_string(payload, "name", 100)?;
            let instructions = required_string(payload, "instructions", 24_000)?;
            let source = required_string(payload, "source", 2048)?;
            let base = name
                .to_ascii_lowercase()
                .chars()
                .map(|ch| if ch.is_ascii_alphanumeric() { ch } else { '_' })
                .collect::<String>()
                .split('_')
                .filter(|item| !item.is_empty())
                .collect::<Vec<_>>()
                .join("_");
            let base = base.chars().take(48).collect::<String>();
            let base = if base.is_empty() {
                "downloaded_skill"
            } else {
                &base
            };
            let mut suffix = 1_u32;
            let id = loop {
                let candidate = if suffix == 1 {
                    format!("web_{base}")
                } else {
                    format!("web_{base}_{suffix}")
                };
                let exists: bool = db
                    .query_row(
                        "SELECT EXISTS(SELECT 1 FROM skills WHERE id=?1)",
                        [&candidate],
                        |row| row.get(0),
                    )
                    .map_err(|_| "memory_read_failed")?;
                if !exists {
                    break candidate;
                }
                suffix += 1;
            };
            let now = payload
                .get("created_at")
                .and_then(Value::as_f64)
                .ok_or("invalid_request")?;
            db.execute("INSERT INTO skills(id,name,description,instructions,source,enabled,built_in,created_at) VALUES(?1,?2,'Downloaded text skill. Review it before enabling.',?3,?4,0,0,?5)",params![id,name,instructions,source,now]).map_err(|_|"memory_write_failed")?;
            Ok(json!({"ok":true,"id":id}))
        }
        "create_conversation" => {
            let id = required_string(payload, "conversation_id", 80)?;
            let title = required_string(payload, "title", 160)?;
            let user = required_string(payload, "user_id", 128)?;
            let title_key = required_string(payload, "title_key", 160)?;
            let kind = required_string(payload, "kind", 16)?;
            let now = payload
                .get("created_at")
                .and_then(Value::as_f64)
                .ok_or("invalid_request")?;
            db.execute("INSERT OR IGNORE INTO conversations(id,title,created_at,updated_at,user_id,title_key,kind) VALUES(?1,?2,?3,?3,?4,?5,?6)",params![id,title,now,user,title_key,if kind == "video" { "video" } else { "chat" }]).map_err(|_|"conversation_write_failed")?;
            Ok(json!({"ok":true}))
        }
        "available_title" => {
            let user = required_string(payload, "user_id", 128)?;
            let requested = payload.get("title").and_then(Value::as_str).unwrap_or("");
            let base = requested
                .split_whitespace()
                .collect::<Vec<_>>()
                .join(" ")
                .chars()
                .take(80)
                .collect::<String>();
            let base = if base.is_empty() { "New Chat" } else { &base };
            let exclude = payload.get("exclude_id").and_then(Value::as_str);
            let mut statement = db
                .prepare("SELECT id,title_key FROM conversations WHERE user_id=?1")
                .map_err(|_| "memory_read_failed")?;
            let used = statement
                .query_map([user], |row| {
                    Ok((row.get::<_, String>(0)?, row.get::<_, String>(1)?))
                })
                .map_err(|_| "memory_read_failed")?
                .collect::<Result<Vec<_>, _>>()
                .map_err(|_| "memory_read_failed")?
                .into_iter()
                .filter(|(id, _)| Some(id.as_str()) != exclude)
                .map(|(_, key)| key)
                .collect::<std::collections::HashSet<_>>();
            let mut candidate = base.to_owned();
            let mut suffix = 2_u32;
            while used.contains(&candidate.to_lowercase()) {
                let ending = format!(" ({suffix})");
                candidate = format!(
                    "{}{}",
                    base.chars()
                        .take(80 - ending.chars().count())
                        .collect::<String>(),
                    ending
                );
                suffix += 1;
            }
            Ok(json!({"ok":true,"title":candidate}))
        }
        "delete_episode" => {
            let id = payload
                .get("episode_id")
                .and_then(Value::as_i64)
                .ok_or("invalid_request")?;
            let conversation = required_string(payload, "conversation_id", 80)?;
            let user = required_string(payload, "user_id", 128)?;
            db.execute_batch("BEGIN IMMEDIATE")
                .map_err(|_| "memory_write_failed")?;
            let exists: bool = db.query_row("SELECT EXISTS(SELECT 1 FROM episodes WHERE id=?1 AND conversation_id=?2 AND user_id=?3)",params![id,conversation,user],|row|row.get(0)).map_err(|_|"memory_read_failed")?;
            if !exists {
                db.execute_batch("ROLLBACK").ok();
                return Ok(json!({"ok":true,"deleted":false}));
            }
            if has_fts(&db) {
                db.execute(
                    "DELETE FROM memory_search WHERE kind='episode' AND item_id=?1",
                    [id.to_string()],
                )
                .map_err(|_| "memory_search_index_failed")?;
            }
            db.execute(
                "DELETE FROM episodes WHERE id=?1 AND conversation_id=?2 AND user_id=?3",
                params![id, conversation, user],
            )
            .map_err(|_| "memory_write_failed")?;
            let latest: Option<f64> = db
                .query_row(
                    "SELECT max(created_at) FROM episodes WHERE conversation_id=?1 AND user_id=?2",
                    params![conversation, user],
                    |row| row.get(0),
                )
                .map_err(|_| "memory_read_failed")?;
            if let Some(updated) = latest {
                db.execute(
                    "UPDATE conversations SET updated_at=?1 WHERE id=?2 AND user_id=?3",
                    params![updated, conversation, user],
                )
                .map_err(|_| "memory_write_failed")?;
            } else {
                db.execute(
                    "DELETE FROM conversations WHERE id=?1 AND user_id=?2",
                    params![conversation, user],
                )
                .map_err(|_| "memory_write_failed")?;
            }
            db.execute_batch("COMMIT")
                .map_err(|_| "memory_write_failed")?;
            Ok(json!({"ok":true,"deleted":true,"conversation_deleted":latest.is_none()}))
        }
        "delete_recent_action" => {
            let id = payload
                .get("episode_id")
                .and_then(Value::as_i64)
                .ok_or("invalid_request")?;
            let user = required_string(payload, "user_id", 128)?;
            let row: Option<(String,String)> = db.query_row("SELECT user_text,outcome FROM episodes WHERE id=?1 AND user_id=?2 AND actions!='[]'",params![id,user],|row|Ok((row.get(0)?,row.get(1)?))).optional().map_err(|_|"memory_read_failed")?;
            let Some((user_text, outcome)) = row else {
                return Ok(json!({"ok":true,"changed":false}));
            };
            db.execute(
                "UPDATE episodes SET actions='[]' WHERE id=?1 AND user_id=?2",
                params![id, user],
            )
            .map_err(|_| "memory_write_failed")?;
            if has_fts(&db) {
                db.execute(
                    "DELETE FROM memory_search WHERE kind='episode' AND item_id=?1",
                    [id.to_string()],
                )
                .map_err(|_| "memory_search_index_failed")?;
                db.execute(
                    "INSERT INTO memory_search(kind,item_id,searchable) VALUES('episode',?1,?2)",
                    params![id.to_string(), format!("{user_text} {outcome}")],
                )
                .map_err(|_| "memory_search_index_failed")?;
            }
            Ok(json!({"ok":true,"changed":true}))
        }
        "add_episode" => add_memory_episode(&db, payload),
        "conversation_user" | "needs_conversation_title" => {
            let id = required_string(payload, "conversation_id", 80)?;
            if operation == "conversation_user" {
                let value: Option<String> = db
                    .query_row(
                        "SELECT user_id FROM conversations WHERE id=?1",
                        [id],
                        |row| row.get(0),
                    )
                    .optional()
                    .map_err(|_| "memory_read_failed")?;
                Ok(json!({"ok":true,"value":value}))
            } else {
                let user = required_string(payload, "user_id", 128)?;
                let title: Option<String> = db
                    .query_row(
                        "SELECT title FROM conversations WHERE id=?1 AND user_id=?2",
                        params![id, user],
                        |row| row.get(0),
                    )
                    .optional()
                    .map_err(|_| "memory_read_failed")?;
                Ok(json!({"ok":true,"value":title.is_none_or(|title| title == "New Chat")}))
            }
        }
        "rename_conversation" => {
            let id = required_string(payload, "conversation_id", 80)?;
            let user = required_string(payload, "user_id", 128)?;
            let title = required_string(payload, "title", 80)?;
            let title_key = required_string(payload, "title_key", 160)?;
            let exists: bool = db
                .query_row(
                    "SELECT EXISTS(SELECT 1 FROM conversations WHERE id=?1 AND user_id=?2)",
                    params![id, user],
                    |row| row.get(0),
                )
                .map_err(|_| "memory_read_failed")?;
            if !exists {
                return Ok(json!({"ok":true,"changed":false}));
            }
            let conflict: Option<(String,String)> = db.query_row("SELECT id,title FROM conversations WHERE user_id=?1 AND title_key=?2 AND id<>?3 LIMIT 1",params![user,title_key,id],|row|Ok((row.get(0)?,row.get(1)?))).optional().map_err(|_|"memory_read_failed")?;
            if let Some((existing_id, existing_title)) = conflict {
                return Ok(
                    json!({"ok":false,"code":"title_conflict","existing_id":existing_id,"existing_title":existing_title}),
                );
            }
            let now = payload
                .get("updated_at")
                .and_then(Value::as_f64)
                .ok_or("invalid_request")?;
            db.execute("UPDATE conversations SET title=?1,title_key=?2,updated_at=?3 WHERE id=?4 AND user_id=?5",params![title,title_key,now,id,user]).map_err(|_|"memory_write_failed")?;
            Ok(json!({"ok":true,"changed":true}))
        }
        "merge_conversations" => {
            let source = required_string(payload, "source_id", 80)?;
            let target = required_string(payload, "target_id", 80)?;
            let user = required_string(payload, "user_id", 128)?;
            if source == target {
                return Err("invalid_request".to_owned());
            }
            db.execute_batch("BEGIN IMMEDIATE")
                .map_err(|_| "memory_write_failed")?;
            let found: i64 = db
                .query_row(
                    "SELECT count(*) FROM conversations WHERE user_id=?1 AND id IN (?2,?3)",
                    params![user, source, target],
                    |row| row.get(0),
                )
                .map_err(|_| "memory_read_failed")?;
            if found != 2 {
                db.execute_batch("ROLLBACK").ok();
                return Ok(json!({"ok":true,"changed":false}));
            }
            let latest: f64 = db
                .query_row(
                    "SELECT max(updated_at) FROM conversations WHERE user_id=?1 AND id IN (?2,?3)",
                    params![user, source, target],
                    |row| row.get(0),
                )
                .map_err(|_| "memory_read_failed")?;
            db.execute(
                "UPDATE episodes SET conversation_id=?1 WHERE conversation_id=?2 AND user_id=?3",
                params![target, source, user],
            )
            .map_err(|_| "memory_write_failed")?;
            db.execute(
                "UPDATE conversations SET updated_at=?1 WHERE id=?2 AND user_id=?3",
                params![latest, target, user],
            )
            .map_err(|_| "memory_write_failed")?;
            db.execute(
                "DELETE FROM conversations WHERE id=?1 AND user_id=?2",
                params![source, user],
            )
            .map_err(|_| "memory_write_failed")?;
            db.execute_batch("COMMIT")
                .map_err(|_| "memory_write_failed")?;
            Ok(json!({"ok":true,"changed":true}))
        }
        "delete_conversation" => {
            let id = required_string(payload, "conversation_id", 80)?;
            let user = required_string(payload, "user_id", 128)?;
            db.execute_batch("BEGIN IMMEDIATE")
                .map_err(|_| "memory_write_failed")?;
            let exists: bool = db
                .query_row(
                    "SELECT EXISTS(SELECT 1 FROM conversations WHERE id=?1 AND user_id=?2)",
                    params![id, user],
                    |row| row.get(0),
                )
                .map_err(|_| "memory_read_failed")?;
            if !exists {
                db.execute_batch("ROLLBACK").ok();
                return Ok(json!({"ok":true,"changed":false}));
            }
            if has_fts(&db) {
                db.execute("DELETE FROM memory_search WHERE kind='episode' AND CAST(item_id AS INTEGER) IN (SELECT id FROM episodes WHERE conversation_id=?1 AND user_id=?2)",params![id,user]).map_err(|_|"memory_write_failed")?;
            }
            db.execute(
                "DELETE FROM episodes WHERE conversation_id=?1 AND user_id=?2",
                params![id, user],
            )
            .map_err(|_| "memory_write_failed")?;
            db.execute(
                "DELETE FROM conversations WHERE id=?1 AND user_id=?2",
                params![id, user],
            )
            .map_err(|_| "memory_write_failed")?;
            db.execute_batch("COMMIT")
                .map_err(|_| "memory_write_failed")?;
            Ok(json!({"ok":true,"changed":true}))
        }
        "conversations" => {
            let user = required_string(payload, "user_id", 128)?;
            let mut statement = db.prepare("SELECT c.id,c.title,c.updated_at,count(e.id),c.kind FROM conversations c LEFT JOIN episodes e ON e.conversation_id=c.id AND e.user_id=c.user_id WHERE c.user_id=?1 GROUP BY c.id ORDER BY c.updated_at DESC").map_err(|_|"memory_read_failed")?;
            let items = statement.query_map([user],|row|Ok(json!({"id":row.get::<_,String>(0)?,"title":row.get::<_,String>(1)?,"updated_at":row.get::<_,f64>(2)?,"message_count":row.get::<_,i64>(3)?,"kind":row.get::<_,String>(4)?}))).map_err(|_|"memory_read_failed")?.collect::<Result<Vec<_>,_>>().map_err(|_|"memory_read_failed")?;
            Ok(json!({"ok":true,"items":items}))
        }
        "conversation_history" => {
            let id = required_string(payload, "conversation_id", 80)?;
            let user = required_string(payload, "user_id", 128)?;
            let limit = payload
                .get("limit")
                .and_then(Value::as_i64)
                .unwrap_or(10_000)
                .clamp(1, 20_000);
            let mut statement = db.prepare("SELECT id,user_text,actions,outcome,created_at,duration_seconds,versions FROM episodes WHERE user_id=?1 AND conversation_id=?2 ORDER BY id DESC LIMIT ?3").map_err(|_|"memory_read_failed")?;
            let mut items = statement
                .query_map(params![user, id, limit], |row| {
                    Ok((
                        row.get::<_, i64>(0)?,
                        row.get::<_, String>(1)?,
                        row.get::<_, String>(2)?,
                        row.get::<_, String>(3)?,
                        row.get::<_, f64>(4)?,
                        row.get::<_, i64>(5)?,
                        row.get::<_, String>(6)?,
                    ))
                })
                .map_err(|_| "memory_read_failed")?
                .collect::<Result<Vec<_>, _>>()
                .map_err(|_| "memory_read_failed")?;
            items.reverse();
            let values = items.into_iter().map(|row|Ok(json!({"id":row.0,"user_text":row.1,"actions":serde_json::from_str::<Value>(&row.2).map_err(|_|"memory_row_corrupt")?,"outcome":row.3,"created_at":row.4,"duration_seconds":row.5,"versions":serde_json::from_str::<Value>(&row.6).map_err(|_|"memory_row_corrupt")?}))).collect::<Result<Vec<_>,String>>()?;
            Ok(json!({"ok":true,"items":values}))
        }
        "relevant_memories" => {
            if !has_fts(&db) {
                return Err("memory_search_unavailable".to_owned());
            }
            let query = required_string(payload, "match", 2048)?;
            let user = required_string(payload, "user_id", 128)?;
            let conversation = payload.get("conversation_id").and_then(Value::as_str);
            let limit = payload
                .get("limit")
                .and_then(Value::as_i64)
                .unwrap_or(5)
                .clamp(0, 100);
            let items = if let Some(conversation) = conversation {
                let sql="SELECT kind,item_id FROM memory_search WHERE memory_search MATCH ?1 AND ((kind='teaching' AND EXISTS(SELECT 1 FROM teachings t WHERE t.id=CAST(item_id AS INTEGER) AND t.user_id=?2)) OR (kind='episode' AND EXISTS(SELECT 1 FROM episodes e WHERE e.id=CAST(item_id AS INTEGER) AND e.user_id=?3 AND e.conversation_id=?4))) ORDER BY bm25(memory_search) LIMIT ?5";
                let mut statement = db.prepare(sql).map_err(|_| "memory_search_failed")?;
                let rows = statement
                    .query_map(params![query, user, user, conversation, limit], |row| {
                        Ok((row.get::<_, String>(0)?, row.get::<_, String>(1)?))
                    })
                    .map_err(|_| "memory_search_failed")?;
                rows.collect::<Result<Vec<_>, _>>()
                    .map_err(|_| "memory_search_failed")?
            } else {
                let sql="SELECT kind,item_id FROM memory_search WHERE memory_search MATCH ?1 AND ((kind='teaching' AND EXISTS(SELECT 1 FROM teachings t WHERE t.id=CAST(item_id AS INTEGER) AND t.user_id=?2)) OR (kind='episode' AND EXISTS(SELECT 1 FROM episodes e WHERE e.id=CAST(item_id AS INTEGER) AND e.user_id=?3))) ORDER BY bm25(memory_search) LIMIT ?4";
                let mut statement = db.prepare(sql).map_err(|_| "memory_search_failed")?;
                let rows = statement
                    .query_map(params![query, user, user, limit], |row| {
                        Ok((row.get::<_, String>(0)?, row.get::<_, String>(1)?))
                    })
                    .map_err(|_| "memory_search_failed")?;
                rows.collect::<Result<Vec<_>, _>>()
                    .map_err(|_| "memory_search_failed")?
            };
            let mut result = Vec::new();
            for (kind, item_id) in items {
                let id = item_id.parse::<i64>().map_err(|_| "memory_row_corrupt")?;
                if kind == "teaching" {
                    let text: Option<String> = db
                        .query_row(
                            "SELECT text FROM teachings WHERE id=?1 AND user_id=?2",
                            params![id, user],
                            |row| row.get(0),
                        )
                        .optional()
                        .map_err(|_| "memory_read_failed")?;
                    if let Some(text) = text {
                        result.push(json!({"kind":"teaching","text":text}));
                    }
                } else if kind == "episode" {
                    let row:Option<(String,String,String)>=db.query_row("SELECT user_text,actions,outcome FROM episodes WHERE id=?1 AND user_id=?2",params![id,user],|row|Ok((row.get(0)?,row.get(1)?,row.get(2)?))).optional().map_err(|_|"memory_read_failed")?;
                    if let Some(row) = row {
                        result.push(json!({"kind":"episode","user_text":row.0,"actions":serde_json::from_str::<Value>(&row.1).map_err(|_|"memory_row_corrupt")?,"outcome":row.2}));
                    }
                }
            }
            Ok(json!({"ok":true,"items":result}))
        }
        "recent_episodes" | "similar_candidates" => {
            let user = required_string(payload, "user_id", 128)?;
            let conversation = payload.get("conversation_id").and_then(Value::as_str);
            let limit = if operation == "similar_candidates" {
                200
            } else {
                payload
                    .get("limit")
                    .and_then(Value::as_i64)
                    .unwrap_or(8)
                    .clamp(1, 20_000)
            };
            let (sql, values) = match (conversation, operation == "similar_candidates") {
                (Some(_), true) => ("SELECT user_text,actions,outcome FROM episodes WHERE user_id=?1 AND conversation_id=?2 ORDER BY id DESC LIMIT 200", vec![user.to_owned(),conversation.unwrap().to_owned()]),
                (Some(_), false) => ("SELECT user_text,actions,outcome FROM episodes WHERE user_id=?1 AND conversation_id=?2 ORDER BY id DESC LIMIT ?3", vec![user.to_owned(),conversation.unwrap().to_owned(),limit.to_string()]),
                (None, true) => ("SELECT user_text,actions,outcome FROM episodes WHERE user_id=?1 ORDER BY id DESC LIMIT 200", vec![user.to_owned()]),
                (None, false) => ("SELECT user_text,actions,outcome FROM episodes WHERE user_id=?1 ORDER BY id DESC LIMIT ?2", vec![user.to_owned(),limit.to_string()]),
            };
            let mut statement = db.prepare(sql).map_err(|_| "memory_read_failed")?;
            let rows = match values.len() {
                1 => statement
                    .query_map([values[0].as_str()], |row| {
                        Ok((
                            row.get::<_, String>(0)?,
                            row.get::<_, String>(1)?,
                            row.get::<_, String>(2)?,
                        ))
                    })
                    .map_err(|_| "memory_read_failed")?
                    .collect::<Result<Vec<_>, _>>()
                    .map_err(|_| "memory_read_failed")?,
                2 => statement
                    .query_map(params![values[0], values[1]], |row| {
                        Ok((
                            row.get::<_, String>(0)?,
                            row.get::<_, String>(1)?,
                            row.get::<_, String>(2)?,
                        ))
                    })
                    .map_err(|_| "memory_read_failed")?
                    .collect::<Result<Vec<_>, _>>()
                    .map_err(|_| "memory_read_failed")?,
                _ => statement
                    .query_map(params![values[0], values[1], limit], |row| {
                        Ok((
                            row.get::<_, String>(0)?,
                            row.get::<_, String>(1)?,
                            row.get::<_, String>(2)?,
                        ))
                    })
                    .map_err(|_| "memory_read_failed")?
                    .collect::<Result<Vec<_>, _>>()
                    .map_err(|_| "memory_read_failed")?,
            };
            let mut rows = rows;
            if operation == "recent_episodes" {
                rows.reverse();
            }
            let items = rows.into_iter().map(|row| Ok(json!({"user_text":row.0,"actions":serde_json::from_str::<Value>(&row.1).map_err(|_|"memory_row_corrupt")?,"outcome":row.2}))).collect::<Result<Vec<_>,String>>()?;
            Ok(json!({"ok":true,"items":items}))
        }
        "recent_action_entries" => {
            let user = required_string(payload, "user_id", 128)?;
            let limit = payload
                .get("limit")
                .and_then(Value::as_i64)
                .unwrap_or(10_000)
                .clamp(1, 20_000);
            let mut statement = db.prepare("SELECT id,user_text,actions,outcome FROM episodes WHERE user_id=?1 AND actions!='[]' ORDER BY id DESC LIMIT ?2").map_err(|_|"memory_read_failed")?;
            let mut rows = statement
                .query_map(params![user, limit], |row| {
                    Ok((
                        row.get::<_, i64>(0)?,
                        row.get::<_, String>(1)?,
                        row.get::<_, String>(2)?,
                        row.get::<_, String>(3)?,
                    ))
                })
                .map_err(|_| "memory_read_failed")?
                .collect::<Result<Vec<_>, _>>()
                .map_err(|_| "memory_read_failed")?;
            rows.reverse();
            let items = rows.into_iter().map(|row|Ok(json!({"id":row.0,"user_text":row.1,"actions":serde_json::from_str::<Value>(&row.2).map_err(|_|"memory_row_corrupt")?,"outcome":row.3}))).collect::<Result<Vec<_>,String>>()?;
            Ok(json!({"ok":true,"items":items}))
        }
        "episode_outcome" => {
            let id = payload
                .get("episode_id")
                .and_then(Value::as_i64)
                .ok_or("invalid_request")?;
            let conversation = required_string(payload, "conversation_id", 80)?;
            let user = required_string(payload, "user_id", 128)?;
            let value: Option<String> = db.query_row("SELECT outcome FROM episodes WHERE id=?1 AND conversation_id=?2 AND user_id=?3",params![id,conversation,user],|row|row.get(0)).optional().map_err(|_|"memory_read_failed")?;
            Ok(json!({"ok":true,"value":value}))
        }
        "update_artifact_reference" => update_artifact_reference(&db, payload),
        _ => Err("unsupported_storage_operation".to_owned()),
    }
}

fn migrate_memory_backups(data_root: &Path) -> Result<(), String> {
    let backup_root = data_root.join("backups");
    if !backup_root.is_dir() {
        return Ok(());
    }
    let entries = fs::read_dir(&backup_root).map_err(|_| "backup_directory_unavailable")?;
    let mut sources = Vec::new();
    for entry in entries {
        let path = entry.map_err(|_| "backup_directory_unavailable")?.path();
        if !path
            .file_name()
            .and_then(|value| value.to_str())
            .is_some_and(|name| name.starts_with("memory"))
        {
            continue;
        }
        let raw = path
            .file_name()
            .and_then(|value| value.to_str())
            .ok_or("invalid_backup_path")?;
        let base_name = raw
            .strip_suffix("-wal")
            .or_else(|| raw.strip_suffix("-shm"))
            .unwrap_or(raw);
        let base = path.with_file_name(base_name);
        if !base
            .extension()
            .and_then(|value| value.to_str())
            .is_some_and(|extension| matches!(extension, "sqlite" | "sqlite3"))
        {
            continue;
        }
        if !sources.contains(&base) {
            sources.push(base);
        }
    }
    for path in sources {
        if !has_sqlite_artifacts(&path) {
            continue;
        }
        let name = path.file_name().ok_or("invalid_backup_path")?;
        let encrypted = data_root.join("secure/backups").join(name);
        let recovery = backup_root.join("step7").join(name);
        migrate_plaintext_database(&path, &encrypted, &recovery, Database::Memory)?;
    }
    Ok(())
}

fn ensure_memory_schema(db: &Connection, payload: &Value) -> Result<(), String> {
    db.execute_batch(
        "CREATE TABLE IF NOT EXISTS teachings(id INTEGER PRIMARY KEY AUTOINCREMENT,text TEXT NOT NULL,created_at REAL NOT NULL,user_id TEXT NOT NULL DEFAULT 'default');
         CREATE TABLE IF NOT EXISTS episodes(id INTEGER PRIMARY KEY AUTOINCREMENT,user_text TEXT NOT NULL,actions TEXT NOT NULL,outcome TEXT NOT NULL,created_at REAL NOT NULL,duration_seconds INTEGER NOT NULL DEFAULT 0,versions TEXT NOT NULL DEFAULT '[]',conversation_id TEXT NOT NULL DEFAULT 'default',user_id TEXT NOT NULL DEFAULT 'default');
         CREATE TABLE IF NOT EXISTS conversations(id TEXT PRIMARY KEY,title TEXT NOT NULL,created_at REAL NOT NULL,updated_at REAL NOT NULL,user_id TEXT NOT NULL DEFAULT 'default',title_key TEXT NOT NULL DEFAULT '',kind TEXT NOT NULL DEFAULT 'chat');
         CREATE TABLE IF NOT EXISTS approvals(approval_key TEXT PRIMARY KEY,label TEXT NOT NULL,enabled INTEGER NOT NULL,created_at REAL NOT NULL,updated_at REAL NOT NULL);
         CREATE TABLE IF NOT EXISTS skills(id TEXT PRIMARY KEY,name TEXT NOT NULL,description TEXT NOT NULL,instructions TEXT NOT NULL,source TEXT NOT NULL DEFAULT '',enabled INTEGER NOT NULL,built_in INTEGER NOT NULL,created_at REAL NOT NULL);
         CREATE TABLE IF NOT EXISTS voice_profiles(id TEXT PRIMARY KEY,name TEXT NOT NULL,profile_type TEXT NOT NULL,source TEXT NOT NULL,engine_voice TEXT NOT NULL DEFAULT '',embedding TEXT NOT NULL DEFAULT '',protected INTEGER NOT NULL DEFAULT 0,created_at REAL NOT NULL,updated_at REAL NOT NULL);
         CREATE TABLE IF NOT EXISTS voice_enrollment(id INTEGER PRIMARY KEY CHECK(id=1),embeddings TEXT NOT NULL,updated_at REAL NOT NULL);
         CREATE TABLE IF NOT EXISTS speaker_people(id TEXT PRIMARY KEY,name TEXT NOT NULL,active_language TEXT NOT NULL DEFAULT 'en',is_primary INTEGER NOT NULL DEFAULT 0,created_at REAL NOT NULL);
         CREATE TABLE IF NOT EXISTS speaker_embeddings(id INTEGER PRIMARY KEY AUTOINCREMENT,profile_id TEXT NOT NULL REFERENCES speaker_people(id) ON DELETE CASCADE,language TEXT NOT NULL,sample_index INTEGER NOT NULL,embedding TEXT NOT NULL,model_sha256 TEXT NOT NULL,created_at REAL NOT NULL,UNIQUE(profile_id,language,sample_index));
         CREATE TABLE IF NOT EXISTS speaker_enrollment_sessions(profile_id TEXT NOT NULL REFERENCES speaker_people(id) ON DELETE CASCADE,language TEXT NOT NULL,embeddings TEXT NOT NULL,updated_at REAL NOT NULL,PRIMARY KEY(profile_id,language));
         CREATE TABLE IF NOT EXISTS tara_admin(id INTEGER PRIMARY KEY CHECK(id=1),profile_id TEXT NOT NULL REFERENCES speaker_people(id),password_salt TEXT NOT NULL,password_hash TEXT NOT NULL,iterations INTEGER NOT NULL,created_at REAL NOT NULL);",
    ).map_err(|_|"memory_database_schema_failed".to_owned())?;
    for (table, column, definition) in [
        (
            "episodes",
            "conversation_id",
            "TEXT NOT NULL DEFAULT 'default'",
        ),
        ("episodes", "user_id", "TEXT NOT NULL DEFAULT 'default'"),
        ("episodes", "duration_seconds", "INTEGER NOT NULL DEFAULT 0"),
        ("episodes", "versions", "TEXT NOT NULL DEFAULT '[]'"),
        ("teachings", "user_id", "TEXT NOT NULL DEFAULT 'default'"),
        (
            "conversations",
            "user_id",
            "TEXT NOT NULL DEFAULT 'default'",
        ),
        ("conversations", "title_key", "TEXT NOT NULL DEFAULT ''"),
        ("conversations", "kind", "TEXT NOT NULL DEFAULT 'chat'"),
    ] {
        ensure_column(db, table, column, definition)?;
    }
    db.execute("INSERT OR IGNORE INTO conversations(id,title,created_at,updated_at,user_id,title_key,kind) SELECT 'default','Earlier conversation',min(created_at),max(created_at),'default','','chat' FROM episodes HAVING count(*)>0",[]).map_err(|_|"memory_database_schema_failed")?;
    db.execute("DELETE FROM conversations WHERE NOT EXISTS (SELECT 1 FROM episodes e WHERE e.conversation_id=conversations.id)",[]).map_err(|_|"memory_database_schema_failed")?;
    db.execute(
        "UPDATE conversations SET title_key=lower(trim(title)) WHERE title_key=''",
        [],
    )
    .map_err(|_| "memory_database_schema_failed")?;
    let _ = db.execute_batch("CREATE UNIQUE INDEX IF NOT EXISTS conversations_user_title_unique ON conversations(user_id,title_key)");
    let now = payload
        .get("created_at")
        .and_then(Value::as_f64)
        .unwrap_or(0.0);
    db.execute("INSERT OR IGNORE INTO voice_profiles(id,name,profile_type,source,embedding,protected,created_at,updated_at) VALUES('user_primary','Your voice','speaker','local enrollment','',1,?1,?1)",[now]).map_err(|_|"memory_database_schema_failed")?;
    let skills = payload
        .get("built_in_skills")
        .and_then(Value::as_array)
        .cloned()
        .unwrap_or_default();
    for skill in skills {
        let Some(id) = skill.get("id").and_then(Value::as_str) else {
            continue;
        };
        let Some(name) = skill.get("name").and_then(Value::as_str) else {
            continue;
        };
        let Some(description) = skill.get("description").and_then(Value::as_str) else {
            continue;
        };
        let Some(instructions) = skill.get("instructions").and_then(Value::as_str) else {
            continue;
        };
        let enabled = skill
            .get("enabled")
            .and_then(Value::as_bool)
            .unwrap_or(false);
        let now = payload
            .get("created_at")
            .and_then(Value::as_f64)
            .unwrap_or(0.0);
        db.execute("INSERT INTO skills(id,name,description,instructions,source,enabled,built_in,created_at) VALUES(?1,?2,?3,?4,'',?5,1,?6) ON CONFLICT(id) DO UPDATE SET name=excluded.name,description=excluded.description,instructions=excluded.instructions",params![id,name,description,instructions,enabled as i64,now]).map_err(|_|"memory_database_schema_failed")?;
    }
    if db.execute_batch("CREATE VIRTUAL TABLE IF NOT EXISTS memory_search USING fts5(kind UNINDEXED,item_id UNINDEXED,searchable)").is_ok() {
        db.execute("INSERT INTO memory_search(kind,item_id,searchable) SELECT 'teaching',CAST(t.id AS TEXT),t.text FROM teachings t WHERE NOT EXISTS(SELECT 1 FROM memory_search m WHERE m.kind='teaching' AND CAST(m.item_id AS INTEGER)=t.id)",[]).map_err(|_|"memory_search_index_failed")?;
        db.execute("INSERT INTO memory_search(kind,item_id,searchable) SELECT 'episode',CAST(e.id AS TEXT),e.user_text || ' ' || e.actions || ' ' || e.outcome FROM episodes e WHERE NOT EXISTS(SELECT 1 FROM memory_search m WHERE m.kind='episode' AND CAST(m.item_id AS INTEGER)=e.id)",[]).map_err(|_|"memory_search_index_failed")?;
    }
    Ok(())
}

fn has_fts(db: &Connection) -> bool {
    db.query_row(
        "SELECT EXISTS(SELECT 1 FROM sqlite_master WHERE type='table' AND name='memory_search')",
        [],
        |row| row.get::<_, bool>(0),
    )
    .unwrap_or(false)
}

fn speaker_profile(db: &Connection, profile_id: &str) -> Result<Value, String> {
    let row: (String, String, String, i64, f64) = db
        .query_row(
            "SELECT id,name,active_language,is_primary,created_at FROM speaker_people WHERE id=?1",
            [profile_id],
            |row| {
                Ok((
                    row.get(0)?,
                    row.get(1)?,
                    row.get(2)?,
                    row.get(3)?,
                    row.get(4)?,
                ))
            },
        )
        .optional()
        .map_err(|_| "memory_read_failed")?
        .ok_or("speaker_profile_not_found")?;
    let admin: Option<String> = db
        .query_row("SELECT profile_id FROM tara_admin WHERE id=1", [], |row| {
            row.get(0)
        })
        .optional()
        .map_err(|_| "memory_read_failed")?;
    let mut statement = db.prepare("SELECT language,count(*) FROM speaker_embeddings WHERE profile_id=?1 GROUP BY language HAVING count(*)>=3 ORDER BY language").map_err(|_|"memory_read_failed")?;
    let languages = statement
        .query_map([profile_id], |row| {
            Ok((row.get::<_, String>(0)?, row.get::<_, i64>(1)?))
        })
        .map_err(|_| "memory_read_failed")?
        .collect::<Result<Vec<_>, _>>()
        .map_err(|_| "memory_read_failed")?;
    let mut pending_statement = db.prepare("SELECT language FROM speaker_enrollment_sessions WHERE profile_id=?1 ORDER BY language").map_err(|_|"memory_read_failed")?;
    let pending = pending_statement
        .query_map([profile_id], |row| row.get::<_, String>(0))
        .map_err(|_| "memory_read_failed")?
        .collect::<Result<Vec<_>, _>>()
        .map_err(|_| "memory_read_failed")?;
    let counts = languages
        .iter()
        .map(|(language, count)| (language.clone(), json!(count)))
        .collect::<serde_json::Map<_, _>>();
    let language_codes = languages
        .iter()
        .map(|(language, _)| json!(language))
        .collect::<Vec<_>>();
    Ok(
        json!({"id":row.0,"name":row.1,"active_language":row.2,"is_primary":row.3 != 0,"is_admin":admin.as_deref()==Some(profile_id),"created_at":row.4,"languages":language_codes,"sample_counts":counts,"enrolled":!languages.is_empty(),"pending_languages":pending}),
    )
}

fn add_primary_voice_sample(db: &Connection, payload: &Value) -> Result<Value, String> {
    let sample: Vec<f64> = payload
        .get("embedding")
        .and_then(Value::as_array)
        .ok_or("invalid_request")?
        .iter()
        .map(|value| value.as_f64().ok_or("invalid_request"))
        .collect::<Result<Vec<_>, _>>()?;
    if sample.is_empty() || sample.len() > 65_536 {
        return Err("invalid_request".to_owned());
    }
    let required = payload
        .get("required_samples")
        .and_then(Value::as_u64)
        .unwrap_or(3)
        .clamp(1, 10) as usize;
    let now = payload
        .get("updated_at")
        .and_then(Value::as_f64)
        .ok_or("invalid_request")?;
    let current: Option<String> = db
        .query_row(
            "SELECT embeddings FROM voice_enrollment WHERE id=1",
            [],
            |row| row.get(0),
        )
        .optional()
        .map_err(|_| "memory_read_failed")?;
    let mut samples: Vec<Vec<f64>> = current
        .as_deref()
        .map(serde_json::from_str)
        .transpose()
        .map_err(|_| "memory_row_corrupt")?
        .unwrap_or_default();
    if samples.len() >= required {
        return Err("voice_enrollment_complete".to_owned());
    }
    samples.push(sample);
    let count = samples.len();
    db.execute("INSERT INTO voice_enrollment(id,embeddings,updated_at) VALUES(1,?1,?2) ON CONFLICT(id) DO UPDATE SET embeddings=excluded.embeddings,updated_at=excluded.updated_at",params![serde_json::to_string(&samples).map_err(|_|"memory_write_failed")?,now]).map_err(|_|"memory_write_failed")?;
    if count == required {
        let dimension = samples.iter().map(Vec::len).min().unwrap_or(0);
        let mean = (0..dimension)
            .map(|index| {
                samples.iter().map(|sample| sample[index]).sum::<f64>() / samples.len() as f64
            })
            .collect::<Vec<_>>();
        let norm = mean
            .iter()
            .map(|value| value * value)
            .sum::<f64>()
            .sqrt()
            .max(1.0);
        let centroid = mean
            .into_iter()
            .map(|value| value / norm)
            .collect::<Vec<_>>();
        db.execute("UPDATE voice_profiles SET embedding=?1,updated_at=?2 WHERE id='user_primary' AND embedding=''",params![serde_json::to_string(&centroid).map_err(|_|"memory_write_failed")?,now]).map_err(|_|"memory_write_failed")?;
        db.execute("DELETE FROM voice_enrollment WHERE id=1", [])
            .map_err(|_| "memory_write_failed")?;
    }
    Ok(json!({"ok":true,"count":count}))
}

fn password_record(password: &str) -> Result<(String, String, i64), String> {
    if password.len() < 8 || password.len() > 256 {
        return Err("admin_password_invalid_length".to_owned());
    }
    let mut salt = [0_u8; 16];
    getrandom(&mut salt).map_err(|_| "secure_random_unavailable")?;
    let mut digest = [0_u8; 32];
    let iterations = 390_000_i64;
    pbkdf2_hmac::<Sha256>(password.as_bytes(), &salt, iterations as u32, &mut digest);
    Ok((encode_hex(&salt), encode_hex(&digest), iterations))
}

fn begin_speaker_enrollment(db: &Connection, payload: &Value) -> Result<Value, String> {
    let name = payload.get("name").and_then(Value::as_str).unwrap_or("");
    if name.len() > 60 || name.chars().any(char::is_control) {
        return Err("invalid_request".to_owned());
    }
    let language = required_string(payload, "language", 16)?;
    let requested = payload
        .get("profile_id")
        .and_then(Value::as_str)
        .unwrap_or("");
    let deferred = payload
        .get("defer_authorization")
        .and_then(Value::as_bool)
        .unwrap_or(false);
    let admin: Option<(String, String, String, i64)> = db
        .query_row(
            "SELECT profile_id,password_salt,password_hash,iterations FROM tara_admin WHERE id=1",
            [],
            |row| Ok((row.get(0)?, row.get(1)?, row.get(2)?, row.get(3)?)),
        )
        .optional()
        .map_err(|_| "memory_read_failed")?;
    let target = if !requested.is_empty() {
        let admin = admin.as_ref().ok_or("admin_not_configured")?;
        if !deferred
            && !verify_password(
                payload
                    .get("password")
                    .and_then(Value::as_str)
                    .unwrap_or(""),
                &admin.1,
                &admin.2,
                admin.3,
            )
        {
            return Err("admin_password_incorrect".to_owned());
        }
        let exists: bool = db
            .query_row(
                "SELECT EXISTS(SELECT 1 FROM speaker_people WHERE id=?1)",
                [requested],
                |row| row.get(0),
            )
            .map_err(|_| "memory_read_failed")?;
        if !exists {
            return Err("speaker_profile_not_found".to_owned());
        }
        requested.to_owned()
    } else {
        if let Some(admin) = admin.as_ref() {
            if !deferred
                && !verify_password(
                    payload
                        .get("password")
                        .and_then(Value::as_str)
                        .unwrap_or(""),
                    &admin.1,
                    &admin.2,
                    admin.3,
                )
            {
                return Err("admin_password_incorrect".to_owned());
            }
        } else if !deferred
            && payload
                .get("initial_password")
                .and_then(Value::as_str)
                .unwrap_or("")
                .len()
                < 8
        {
            return Err("admin_password_invalid_length".to_owned());
        }
        let id = required_string(payload, "new_profile_id", 64)?;
        if !id.starts_with("speaker_")
            || id.len() != 32
            || !id[8..].bytes().all(|byte| byte.is_ascii_hexdigit())
        {
            return Err("invalid_request".to_owned());
        }
        let now = payload
            .get("created_at")
            .and_then(Value::as_f64)
            .ok_or("invalid_request")?;
        if name.trim().is_empty() {
            return Err("speaker_profile_name_invalid".to_owned());
        }
        db.execute("INSERT INTO speaker_people(id,name,active_language,is_primary,created_at) VALUES(?1,?2,?3,0,?4)",params![id,name,language,now]).map_err(|_|"memory_write_failed")?;
        if admin.is_none() && !deferred {
            let (salt, hash, iterations) = password_record(
                payload
                    .get("initial_password")
                    .and_then(Value::as_str)
                    .unwrap_or(""),
            )?;
            db.execute("INSERT INTO tara_admin(id,profile_id,password_salt,password_hash,iterations,created_at) VALUES(1,?1,?2,?3,?4,?5)",params![id,salt,hash,iterations,now]).map_err(|_|"memory_write_failed")?;
            db.execute("UPDATE speaker_people SET is_primary=1 WHERE id=?1", [id])
                .map_err(|_| "memory_write_failed")?;
        }
        id.to_owned()
    };
    let count: i64 = db
        .query_row(
            "SELECT count(*) FROM speaker_embeddings WHERE profile_id=?1 AND language=?2",
            params![target, language],
            |row| row.get(0),
        )
        .map_err(|_| "memory_read_failed")?;
    if count >= 3 {
        return Err("speaker_enrollment_already_complete".to_owned());
    }
    let now = payload
        .get("updated_at")
        .and_then(Value::as_f64)
        .ok_or("invalid_request")?;
    db.execute("INSERT OR IGNORE INTO speaker_enrollment_sessions(profile_id,language,embeddings,updated_at) VALUES(?1,?2,'[]',?3)",params![target,language,now]).map_err(|_|"memory_write_failed")?;
    let raw:String=db.query_row("SELECT embeddings FROM speaker_enrollment_sessions WHERE profile_id=?1 AND language=?2",params![target,language],|row|row.get(0)).map_err(|_|"memory_read_failed")?;
    let sample_count: usize = serde_json::from_str::<Vec<Value>>(&raw)
        .map_err(|_| "memory_row_corrupt")?
        .len();
    Ok(
        json!({"ok":true,"profile":speaker_profile(db,&target)?,"language":language,"sample_count":sample_count}),
    )
}

fn complete_speaker_enrollment(db: &Connection, payload: &Value) -> Result<Value, String> {
    let id = required_string(payload, "profile_id", 128)?;
    let name = payload.get("name").and_then(Value::as_str).unwrap_or("");
    let is_new = payload
        .get("is_new")
        .and_then(Value::as_bool)
        .unwrap_or(true);
    let exists: bool = db
        .query_row(
            "SELECT EXISTS(SELECT 1 FROM speaker_people WHERE id=?1)",
            [id],
            |row| row.get(0),
        )
        .map_err(|_| "memory_read_failed")?;
    if !exists {
        return Err("speaker_profile_not_found".to_owned());
    }
    if is_new && (name.trim().is_empty() || name.len() > 60) {
        return Err("speaker_profile_name_invalid".to_owned());
    }
    let admin: Option<(String, String, i64)> = db
        .query_row(
            "SELECT password_salt,password_hash,iterations FROM tara_admin WHERE id=1",
            [],
            |row| Ok((row.get(0)?, row.get(1)?, row.get(2)?)),
        )
        .optional()
        .map_err(|_| "memory_read_failed")?;
    if let Some((salt, hash, iterations)) = admin {
        if !verify_password(
            payload
                .get("password")
                .and_then(Value::as_str)
                .unwrap_or(""),
            &salt,
            &hash,
            iterations,
        ) {
            return Err("admin_password_incorrect".to_owned());
        }
    } else {
        let initial = payload
            .get("initial_password")
            .and_then(Value::as_str)
            .unwrap_or("");
        if initial.len() < 8 || initial.len() > 256 {
            return Err("admin_password_invalid_length".to_owned());
        }
        if initial
            != payload
                .get("confirm_password")
                .and_then(Value::as_str)
                .unwrap_or("")
        {
            return Err("admin_password_mismatch".to_owned());
        }
        let (salt, hash, iterations) = password_record(initial)?;
        let now = payload
            .get("updated_at")
            .and_then(Value::as_f64)
            .ok_or("invalid_request")?;
        db.execute("INSERT INTO tara_admin(id,profile_id,password_salt,password_hash,iterations,created_at) VALUES(1,?1,?2,?3,?4,?5)",params![id,salt,hash,iterations,now]).map_err(|_|"memory_write_failed")?;
        db.execute("UPDATE speaker_people SET is_primary=1 WHERE id=?1", [id])
            .map_err(|_| "memory_write_failed")?;
    }
    if is_new {
        db.execute(
            "UPDATE speaker_people SET name=?1 WHERE id=?2",
            params![name.trim(), id],
        )
        .map_err(|_| "memory_write_failed")?;
    }
    Ok(json!({"ok":true,"profile":speaker_profile(db,id)?}))
}

fn add_speaker_sample(db: &Connection, payload: &Value) -> Result<Value, String> {
    let id = required_string(payload, "profile_id", 128)?;
    let language = required_string(payload, "language", 16)?;
    let embedding = payload
        .get("embedding")
        .and_then(Value::as_array)
        .ok_or("invalid_request")?;
    let model = required_string(payload, "model_sha256", 128)?;
    let required = payload
        .get("required_samples")
        .and_then(Value::as_u64)
        .unwrap_or(3)
        .clamp(1, 10) as usize;
    let raw:Option<String>=db.query_row("SELECT embeddings FROM speaker_enrollment_sessions WHERE profile_id=?1 AND language=?2",params![id,language],|row|row.get(0)).optional().map_err(|_|"memory_read_failed")?;
    let Some(raw) = raw else {
        return Err("speaker_enrollment_not_started".to_owned());
    };
    let mut samples: Vec<Value> = serde_json::from_str(&raw).map_err(|_| "memory_row_corrupt")?;
    if samples.len() >= required {
        return Err("speaker_enrollment_complete".to_owned());
    }
    samples.push(Value::Array(embedding.clone()));
    let now = payload
        .get("created_at")
        .and_then(Value::as_f64)
        .ok_or("invalid_request")?;
    if samples.len() == required {
        for (index, vector) in samples.iter().enumerate() {
            db.execute("INSERT INTO speaker_embeddings(profile_id,language,sample_index,embedding,model_sha256,created_at) VALUES(?1,?2,?3,?4,?5,?6)",params![id,language,index as i64+1,serde_json::to_string(vector).map_err(|_|"memory_write_failed")?,model,now]).map_err(|_|"memory_write_failed")?;
        }
        db.execute(
            "DELETE FROM speaker_enrollment_sessions WHERE profile_id=?1 AND language=?2",
            params![id, language],
        )
        .map_err(|_| "memory_write_failed")?;
        let active: Option<String> = db
            .query_row(
                "SELECT active_language FROM speaker_people WHERE id=?1",
                [id],
                |row| row.get(0),
            )
            .optional()
            .map_err(|_| "memory_read_failed")?;
        let enrolled: bool = if let Some(active) = active {
            db.query_row("SELECT EXISTS(SELECT 1 FROM speaker_embeddings WHERE profile_id=?1 AND language=?2 GROUP BY language HAVING count(*)>=3)",params![id,active],|row|row.get(0)).map_err(|_|"memory_read_failed")?
        } else {
            false
        };
        if !enrolled {
            db.execute(
                "UPDATE speaker_people SET active_language=?1 WHERE id=?2",
                params![language, id],
            )
            .map_err(|_| "memory_write_failed")?;
        }
    } else {
        db.execute("UPDATE speaker_enrollment_sessions SET embeddings=?1,updated_at=?2 WHERE profile_id=?3 AND language=?4",params![serde_json::to_string(&samples).map_err(|_|"memory_write_failed")?,now,id,language]).map_err(|_|"memory_write_failed")?;
    }
    Ok(
        json!({"ok":true,"sample_count":samples.len(),"complete":samples.len()==required,"profile":speaker_profile(db,id)?,"language":language}),
    )
}

fn set_speaker_admin(db: &Connection, payload: &Value, operation: &str) -> Result<Value, String> {
    let password = payload
        .get("password")
        .and_then(Value::as_str)
        .unwrap_or("");
    let admin: Option<(String, String, i64)> = db
        .query_row(
            "SELECT password_salt,password_hash,iterations FROM tara_admin WHERE id=1",
            [],
            |row| Ok((row.get(0)?, row.get(1)?, row.get(2)?)),
        )
        .optional()
        .map_err(|_| "memory_read_failed")?;
    let Some((salt, hash, iterations)) = admin else {
        return Err("admin_not_configured".to_owned());
    };
    if !verify_password(password, &salt, &hash, iterations) {
        return Err("admin_password_incorrect".to_owned());
    }
    let id = required_string(payload, "profile_id", 128)?;
    let profile = speaker_profile(db, id)?;
    if !profile["enrolled"].as_bool().unwrap_or(false) {
        return Err("speaker_profile_not_enrolled".to_owned());
    }
    if operation == "set_primary_speaker" {
        db.execute("UPDATE speaker_people SET is_primary=0", [])
            .map_err(|_| "memory_write_failed")?;
        db.execute("UPDATE speaker_people SET is_primary=1 WHERE id=?1", [id])
            .map_err(|_| "memory_write_failed")?;
    } else {
        db.execute("UPDATE tara_admin SET profile_id=?1 WHERE id=1", [id])
            .map_err(|_| "memory_write_failed")?;
    }
    Ok(json!({"ok":true,"profile":speaker_profile(db,id)?}))
}

fn delete_speaker_enrollment(db: &Connection, payload: &Value) -> Result<Value, String> {
    let id = required_string(payload, "profile_id", 128)?;
    let language = required_string(payload, "language", 16)?;
    let profile = speaker_profile(db, id)?;
    if !profile["languages"]
        .as_array()
        .is_some_and(|items| items.iter().any(|item| item.as_str() == Some(language)))
    {
        return Err("speaker_enrollment_not_found".to_owned());
    }
    db.execute(
        "DELETE FROM speaker_embeddings WHERE profile_id=?1 AND language=?2",
        params![id, language],
    )
    .map_err(|_| "memory_write_failed")?;
    db.execute(
        "DELETE FROM speaker_enrollment_sessions WHERE profile_id=?1 AND language=?2",
        params![id, language],
    )
    .map_err(|_| "memory_write_failed")?;
    let remaining = profile["languages"]
        .as_array()
        .unwrap()
        .iter()
        .filter_map(Value::as_str)
        .filter(|item| *item != language)
        .collect::<Vec<_>>();
    if profile["active_language"].as_str() == Some(language) {
        let new_language = remaining.first().copied().unwrap_or("en");
        db.execute(
            "UPDATE speaker_people SET active_language=?1 WHERE id=?2",
            params![new_language, id],
        )
        .map_err(|_| "memory_write_failed")?;
    }
    Ok(json!({"ok":true,"profile":speaker_profile(db,id)?}))
}

fn identify_speaker(db: &Connection, payload: &Value) -> Result<Value, String> {
    let model = required_string(payload, "model_sha256", 128)?;
    let language = payload.get("language").and_then(Value::as_str);
    let actual = payload
        .get("embedding")
        .and_then(Value::as_array)
        .ok_or("invalid_request")?
        .iter()
        .map(|value| value.as_f64().ok_or("invalid_request"))
        .collect::<Result<Vec<_>, _>>()?;
    let threshold = payload
        .get("threshold")
        .and_then(Value::as_f64)
        .ok_or("invalid_request")?;
    let normalized_norm = actual
        .iter()
        .map(|value| value * value)
        .sum::<f64>()
        .sqrt()
        .max(1.0);
    let query = if language.is_some() {
        "SELECT profile_id,language,embedding FROM speaker_embeddings WHERE model_sha256=?1 AND language=?2"
    } else {
        "SELECT profile_id,language,embedding FROM speaker_embeddings WHERE model_sha256=?1"
    };
    let mut statement = db.prepare(query).map_err(|_| "memory_read_failed")?;
    let rows = if let Some(language) = language {
        statement
            .query_map(params![model, language], |row| {
                Ok((
                    row.get::<_, String>(0)?,
                    row.get::<_, String>(1)?,
                    row.get::<_, String>(2)?,
                ))
            })
            .map_err(|_| "memory_read_failed")?
            .collect::<Result<Vec<_>, _>>()
            .map_err(|_| "memory_read_failed")?
    } else {
        statement
            .query_map([model], |row| {
                Ok((
                    row.get::<_, String>(0)?,
                    row.get::<_, String>(1)?,
                    row.get::<_, String>(2)?,
                ))
            })
            .map_err(|_| "memory_read_failed")?
            .collect::<Result<Vec<_>, _>>()
            .map_err(|_| "memory_read_failed")?
    };
    let mut best: Option<(String, String, f64)> = None;
    for (id, lang, raw) in rows {
        let vector: Vec<f64> = serde_json::from_str(&raw).map_err(|_| "memory_row_corrupt")?;
        if vector.len() != actual.len() {
            continue;
        }
        let score = vector
            .iter()
            .zip(&actual)
            .map(|(left, right)| left * (right / normalized_norm))
            .sum::<f64>();
        if best.as_ref().is_none_or(|value| score > value.2) {
            best = Some((id, lang, score));
        }
    }
    if let Some((id, language, score)) = best {
        if score >= threshold {
            return Ok(
                json!({"ok":true,"profile":speaker_profile(db,&id)?,"language":language,"score":score}),
            );
        }
        return Ok(json!({"ok":true,"profile":null,"language":null,"score":score}));
    }
    Ok(json!({"ok":true,"profile":null,"language":null,"score":0.0}))
}

fn export_speaker_data(db: &Connection, payload: &Value, operation: &str) -> Result<Value, String> {
    let id = required_string(payload, "profile_id", 128)?;
    let profile = speaker_profile(db, id)?;
    let query = if operation == "export_speaker_profile" {
        "SELECT language,sample_index,embedding,model_sha256,created_at FROM speaker_embeddings WHERE profile_id=?1 ORDER BY language,sample_index"
    } else {
        "SELECT language,sample_index,embedding,model_sha256,created_at FROM speaker_embeddings WHERE profile_id=?1 AND language=?2 ORDER BY sample_index"
    };
    let mut statement = db.prepare(query).map_err(|_| "memory_read_failed")?;
    let rows = if operation == "export_speaker_profile" {
        statement
            .query_map([id], |row| {
                Ok((
                    row.get::<_, String>(0)?,
                    row.get::<_, i64>(1)?,
                    row.get::<_, String>(2)?,
                    row.get::<_, String>(3)?,
                    row.get::<_, f64>(4)?,
                ))
            })
            .map_err(|_| "memory_read_failed")?
            .collect::<Result<Vec<_>, _>>()
            .map_err(|_| "memory_read_failed")?
    } else {
        let language = required_string(payload, "language", 16)?;
        statement
            .query_map(params![id, language], |row| {
                Ok((
                    row.get::<_, String>(0)?,
                    row.get::<_, i64>(1)?,
                    row.get::<_, String>(2)?,
                    row.get::<_, String>(3)?,
                    row.get::<_, f64>(4)?,
                ))
            })
            .map_err(|_| "memory_read_failed")?
            .collect::<Result<Vec<_>, _>>()
            .map_err(|_| "memory_read_failed")?
    };
    let embeddings=rows.into_iter().map(|row|Ok(json!({"language":row.0,"sample_index":row.1,"embedding":serde_json::from_str::<Value>(&row.2).map_err(|_|"memory_row_corrupt")?,"model_sha256":row.3,"created_at":row.4}))).collect::<Result<Vec<_>,String>>()?;
    if operation == "export_speaker_profile" {
        Ok(
            json!({"ok":true,"export":{"format":"tara-speaker-profile-v1","profile":profile,"embeddings":embeddings}}),
        )
    } else {
        let language = required_string(payload, "language", 16)?;
        Ok(
            json!({"ok":true,"export":{"format":"tara-speaker-enrollment-v1","profile":{"id":profile["id"],"name":profile["name"]},"language":language,"embeddings":embeddings.into_iter().map(|mut row|{if let Some(object)=row.as_object_mut(){object.remove("language");}row}).collect::<Vec<_>>()}}),
        )
    }
}

fn verify_password(password: &str, salt_hex: &str, expected_hex: &str, iterations: i64) -> bool {
    if password.is_empty() || password.len() > 256 || !(1..=1_000_000).contains(&iterations) {
        return false;
    }
    let Some(salt) = decode_hex(salt_hex) else {
        return false;
    };
    let Some(expected) = decode_hex(expected_hex) else {
        return false;
    };
    let mut digest = [0_u8; 32];
    pbkdf2_hmac::<Sha256>(password.as_bytes(), &salt, iterations as u32, &mut digest);
    digest.as_slice().ct_eq(expected.as_slice()).into()
}

fn decode_hex(value: &str) -> Option<Vec<u8>> {
    if value.len() % 2 != 0 || !value.bytes().all(|byte| byte.is_ascii_hexdigit()) {
        return None;
    }
    value
        .as_bytes()
        .chunks_exact(2)
        .map(|pair| {
            let high = (pair[0] as char).to_digit(16)? as u8;
            let low = (pair[1] as char).to_digit(16)? as u8;
            Some((high << 4) | low)
        })
        .collect()
}

fn add_memory_episode(db: &Connection, payload: &Value) -> Result<Value, String> {
    let user = required_string(payload, "user_id", 128)?;
    let conversation = required_string(payload, "conversation_id", 80)?;
    let user_text = required_string(payload, "user_text", 100_000)?;
    let outcome = required_string(payload, "outcome", 200_000)?;
    let actions_value = payload
        .get("actions")
        .filter(|value| value.is_array())
        .ok_or("invalid_request")?;
    let actions = serde_json::to_string(actions_value).map_err(|_| "invalid_request")?;
    let now = payload
        .get("created_at")
        .and_then(Value::as_f64)
        .ok_or("invalid_request")?;
    let duration = payload
        .get("duration_seconds")
        .and_then(Value::as_i64)
        .unwrap_or(0)
        .max(0);
    let suggested_title = payload
        .get("conversation_title")
        .and_then(Value::as_str)
        .unwrap_or(user_text);
    let title = suggested_title
        .split_whitespace()
        .collect::<Vec<_>>()
        .join(" ")
        .chars()
        .take(80)
        .collect::<String>();
    let title = if title.is_empty() { "New Chat" } else { &title };
    let title_key = payload
        .get("title_key")
        .and_then(Value::as_str)
        .unwrap_or(title)
        .to_owned();
    db.execute_batch("BEGIN IMMEDIATE")
        .map_err(|_| "memory_write_failed")?;
    let existing: Option<(String, String)> = db
        .query_row(
            "SELECT user_id,title FROM conversations WHERE id=?1",
            [conversation],
            |row| Ok((row.get(0)?, row.get(1)?)),
        )
        .optional()
        .map_err(|_| "memory_read_failed")?;
    if existing.as_ref().is_some_and(|row| row.0 != user) {
        db.execute_batch("ROLLBACK").ok();
        return Err("conversation_owner_mismatch".to_owned());
    }
    if existing.is_none() {
        db.execute("INSERT INTO conversations(id,title,created_at,updated_at,user_id,title_key) VALUES(?1,?2,?3,?3,?4,?5)",params![conversation,title,now,user,title_key]).map_err(|_|"conversation_write_failed")?;
    } else if existing.as_ref().is_some_and(|row| row.1 == "New Chat") {
        db.execute("UPDATE conversations SET title=?1,title_key=?2,updated_at=?3 WHERE id=?4 AND user_id=?5",params![title,title_key,now,conversation,user]).map_err(|_|"conversation_write_failed")?;
    } else {
        db.execute(
            "UPDATE conversations SET updated_at=?1 WHERE id=?2 AND user_id=?3",
            params![now, conversation, user],
        )
        .map_err(|_| "conversation_write_failed")?;
    }
    let replace_id = payload
        .get("replace_episode_id")
        .and_then(Value::as_i64)
        .filter(|id| *id > 0);
    let episode_id = if let Some(id) = replace_id {
        let prior: Option<(String,String,String,f64,i64,String)> = db.query_row("SELECT user_text,actions,outcome,created_at,duration_seconds,versions FROM episodes WHERE id=?1 AND conversation_id=?2 AND user_id=?3",params![id,conversation,user],|row|Ok((row.get(0)?,row.get(1)?,row.get(2)?,row.get(3)?,row.get(4)?,row.get(5)?))).optional().map_err(|_|"memory_read_failed")?;
        let Some(prior) = prior else {
            db.execute_batch("ROLLBACK").ok();
            return Err("episode_to_replace_not_found".to_owned());
        };
        let mut versions: Vec<Value> =
            serde_json::from_str(&prior.5).map_err(|_| "memory_row_corrupt")?;
        let previous = json!({"user":prior.0,"actions":serde_json::from_str::<Value>(&prior.1).map_err(|_|"memory_row_corrupt")?,"assistant":prior.2,"created_at":prior.3,"duration_seconds":prior.4});
        if versions.last() != Some(&previous) {
            versions.push(previous);
        }
        let versions = serde_json::to_string(&versions).map_err(|_| "memory_write_failed")?;
        db.execute("UPDATE episodes SET user_text=?1,actions=?2,outcome=?3,created_at=?4,duration_seconds=?5,versions=?6 WHERE id=?7",params![user_text,actions,outcome,now,duration,versions,id]).map_err(|_|"memory_write_failed")?;
        id
    } else {
        db.execute("INSERT INTO episodes(user_text,actions,outcome,created_at,conversation_id,user_id,duration_seconds) VALUES(?1,?2,?3,?4,?5,?6,?7)",params![user_text,actions,outcome,now,conversation,user,duration]).map_err(|_|"memory_write_failed")?;
        db.last_insert_rowid()
    };
    if has_fts(db) {
        db.execute(
            "DELETE FROM memory_search WHERE kind='episode' AND item_id=?1",
            [episode_id.to_string()],
        )
        .map_err(|_| "memory_search_index_failed")?;
        db.execute(
            "INSERT INTO memory_search(kind,item_id,searchable) VALUES('episode',?1,?2)",
            params![
                episode_id.to_string(),
                format!("{user_text} {actions} {outcome}")
            ],
        )
        .map_err(|_| "memory_search_index_failed")?;
    }
    db.execute_batch("COMMIT")
        .map_err(|_| "memory_write_failed")?;
    Ok(json!({"ok":true,"id":episode_id}))
}

fn update_artifact_reference(db: &Connection, payload: &Value) -> Result<Value, String> {
    let token = required_string(payload, "token", 32)?;
    let replacement = required_string(payload, "replacement", 10_000)?;
    let user = required_string(payload, "user_id", 128)?;
    if !valid_media_token(token) {
        return Err("invalid_request".to_owned());
    }
    let pattern = regex::Regex::new(&format!(
        r"(?i)!\[([^\]]*)\]\(tara-artifact:{}\)",
        regex::escape(token)
    ))
    .map_err(|_| "invalid_request")?;
    let mut statement = db
        .prepare("SELECT id,outcome FROM episodes WHERE user_id=?1 AND outcome LIKE ?2")
        .map_err(|_| "memory_read_failed")?;
    let rows = statement
        .query_map(params![user, format!("%tara-artifact:{token}%")], |row| {
            Ok((row.get::<_, i64>(0)?, row.get::<_, String>(1)?))
        })
        .map_err(|_| "memory_read_failed")?
        .collect::<Result<Vec<_>, _>>()
        .map_err(|_| "memory_read_failed")?;
    let mut updated = 0;
    for (id, outcome) in rows {
        let revised = pattern.replace_all(&outcome, regex::NoExpand(replacement));
        let count = pattern.find_iter(&outcome).count();
        if count == 0 {
            continue;
        }
        db.execute(
            "UPDATE episodes SET outcome=?1 WHERE id=?2 AND user_id=?3",
            params![revised, id, user],
        )
        .map_err(|_| "memory_write_failed")?;
        if has_fts(db) {
            let row: (String, String) = db
                .query_row(
                    "SELECT user_text,actions FROM episodes WHERE id=?1 AND user_id=?2",
                    params![id, user],
                    |row| Ok((row.get(0)?, row.get(1)?)),
                )
                .map_err(|_| "memory_read_failed")?;
            db.execute(
                "DELETE FROM memory_search WHERE kind='episode' AND item_id=?1",
                [id.to_string()],
            )
            .map_err(|_| "memory_search_index_failed")?;
            db.execute(
                "INSERT INTO memory_search(kind,item_id,searchable) VALUES('episode',?1,?2)",
                params![id.to_string(), format!("{} {} {}", row.0, row.1, revised)],
            )
            .map_err(|_| "memory_search_index_failed")?;
        }
        updated += count;
    }
    Ok(json!({"ok":true,"count":updated}))
}

fn ensure_column(
    db: &Connection,
    table: &str,
    column: &str,
    definition: &str,
) -> Result<(), String> {
    let mut statement = db
        .prepare(&format!(
            "PRAGMA table_info(\"{}\")",
            table.replace('"', "\"\"")
        ))
        .map_err(|_| "memory_database_schema_failed")?;
    let columns = statement
        .query_map([], |row| row.get::<_, String>(1))
        .map_err(|_| "memory_database_schema_failed")?
        .collect::<Result<Vec<_>, _>>()
        .map_err(|_| "memory_database_schema_failed")?;
    if !columns.iter().any(|item| item == column) {
        db.execute_batch(&format!(
            "ALTER TABLE \"{}\" ADD COLUMN \"{}\" {}",
            table, column, definition
        ))
        .map_err(|_| "memory_database_schema_failed")?;
    }
    Ok(())
}

fn video_values(
    payload: &Value,
) -> Result<
    (
        String,
        String,
        String,
        String,
        f64,
        String,
        i64,
        String,
        String,
        f64,
        f64,
    ),
    String,
> {
    let id = video_id(payload)?;
    let title = required_string(payload, "title", 120)?.to_owned();
    let mode = required_string(payload, "mode", 16)?.to_owned();
    let prompt = required_string(payload, "prompt", 20_000)?.to_owned();
    let target_duration = payload
        .get("target_duration")
        .and_then(Value::as_f64)
        .filter(|value| (1.0..=30.0).contains(value))
        .ok_or("invalid_request")?;
    let aspect_ratio = required_string(payload, "aspect_ratio", 8)?.to_owned();
    let frame_rate = payload
        .get("frame_rate")
        .and_then(Value::as_i64)
        .filter(|value| [12, 15, 24, 25, 30, 50, 60].contains(value))
        .ok_or("invalid_request")?;
    let output_path = payload
        .get("output_path")
        .and_then(Value::as_str)
        .ok_or("invalid_request")?
        .to_owned();
    let manifest = payload
        .get("manifest")
        .filter(|value| value.is_object())
        .ok_or("invalid_request")?;
    let manifest = serde_json::to_string(manifest).map_err(|_| "invalid_request")?;
    let created_at = payload
        .get("created_at")
        .and_then(Value::as_f64)
        .ok_or("invalid_request")?;
    let updated_at = payload
        .get("updated_at")
        .and_then(Value::as_f64)
        .ok_or("invalid_request")?;
    if !matches!(mode.as_str(), "script" | "prompt")
        || !matches!(aspect_ratio.as_str(), "16:9" | "9:16")
    {
        return Err("invalid_request".to_owned());
    }
    Ok((
        id,
        title,
        mode,
        prompt,
        target_duration,
        aspect_ratio,
        frame_rate,
        output_path,
        manifest,
        created_at,
        updated_at,
    ))
}

fn video_id(payload: &Value) -> Result<String, String> {
    let id = required_string(payload, "id", 36)?;
    if id.len() == 36
        && id
            .bytes()
            .all(|byte| byte.is_ascii_hexdigit() || byte == b'-')
    {
        Ok(id.to_owned())
    } else {
        Err("invalid_request".to_owned())
    }
}

fn video_row(db: &Connection, id: &str) -> Result<Option<Value>, String> {
    let raw = db.query_row("SELECT id,title,mode,prompt,target_duration,aspect_ratio,frame_rate,output_path,status,manifest,created_at,updated_at FROM video_projects WHERE id=?1",[id],|row| {
        Ok((row.get::<_,String>(0)?,row.get::<_,String>(1)?,row.get::<_,String>(2)?,row.get::<_,String>(3)?,row.get::<_,f64>(4)?,row.get::<_,String>(5)?,row.get::<_,i64>(6)?,row.get::<_,String>(7)?,row.get::<_,String>(8)?,row.get::<_,String>(9)?,row.get::<_,f64>(10)?,row.get::<_,f64>(11)?))
    }).optional().map_err(|_|"video_database_read_failed".to_owned())?;
    raw.map(|row| {
        let manifest: Value = serde_json::from_str(&row.9).map_err(|_|"video_manifest_corrupt".to_owned())?;
        Ok(json!({"id":row.0,"title":row.1,"mode":row.2,"prompt":row.3,"target_duration":row.4,"aspect_ratio":row.5,"frame_rate":row.6,"output_path":row.7,"status":row.8,"manifest":manifest,"created_at":row.10,"updated_at":row.11}))
    }).transpose()
}

fn media_id(payload: &Value) -> Result<String, String> {
    let id = required_string(payload, "id", 32)?;
    if valid_media_token(id) {
        Ok(id.to_owned())
    } else {
        Err("invalid_request".to_owned())
    }
}

fn required_string<'a>(payload: &'a Value, key: &str, max_len: usize) -> Result<&'a str, String> {
    let value = payload
        .get(key)
        .and_then(Value::as_str)
        .ok_or("invalid_request")?;
    if value.is_empty() || value.len() > max_len || value.chars().any(char::is_control) {
        return Err("invalid_request".to_owned());
    }
    Ok(value)
}

fn valid_media_token(value: &str) -> bool {
    value.len() == 32 && value.bytes().all(|byte| byte.is_ascii_hexdigit())
}

fn safe_media_filename(value: &str) -> bool {
    !value.is_empty()
        && value.len() <= 260
        && !value.contains('/')
        && !value.contains('\\')
        && !value.chars().any(char::is_control)
}

fn media_row(db: &Connection, id: &str) -> Result<Option<Value>, String> {
    db.query_row(
        "SELECT id,kind,source,filename,mime_type,file_name,thumbnail_name,width,height,aspect_ratio,created_at,deleted_at FROM media WHERE id=?1",
        [id],
        media_row_value,
    )
    .optional()
    .map_err(|_| "media_database_read_failed".to_owned())
}

fn media_row_value(row: &rusqlite::Row<'_>) -> rusqlite::Result<Value> {
    let id = row.get::<_, String>(0)?;
    let kind = row.get::<_, String>(1)?;
    let source = row.get::<_, String>(2)?;
    let filename = row.get::<_, String>(3)?;
    let mime_type = row.get::<_, String>(4)?;
    let file_name = row.get::<_, String>(5)?;
    let thumbnail_name = row.get::<_, String>(6)?;
    if !valid_media_token(&id)
        || !matches!(kind.as_str(), "image" | "video")
        || !matches!(source.as_str(), "uploaded" | "generated")
        || !safe_media_filename(&filename)
        || !safe_media_filename(&file_name)
        || Path::new(&file_name)
            .file_stem()
            .and_then(|stem| stem.to_str())
            != Some(id.as_str())
        || (!thumbnail_name.is_empty()
            && (Path::new(&thumbnail_name)
                .file_name()
                .and_then(|name| name.to_str())
                != Some(thumbnail_name.as_str())
                || !thumbnail_name.ends_with(".jpg")
                || !valid_media_token(thumbnail_name.trim_end_matches(".jpg"))))
    {
        return Err(rusqlite::Error::InvalidQuery);
    }
    Ok(json!({
        "id": id,
        "kind": kind,
        "source": source,
        "filename": filename,
        "mime_type": mime_type,
        "file_name": file_name,
        "thumbnail_name": thumbnail_name,
        "width": row.get::<_, Option<i64>>(7)?,
        "height": row.get::<_, Option<i64>>(8)?,
        "aspect_ratio": row.get::<_, String>(9)?,
        "created_at": row.get::<_, f64>(10)?,
        "deleted_at": row.get::<_, Option<f64>>(11)?
    }))
}

impl Database {
    fn key_id(self) -> &'static str {
        match self {
            Self::Memory => "memory-v1",
            Self::VideoProjects => "video-projects-v1",
            Self::MediaLibrary => "media-library-v1",
            #[cfg(test)]
            Self::MigrationTest => "migration-test-v1",
        }
    }
}

fn database_key(database: Database, allow_create: bool) -> Result<String, String> {
    #[cfg(test)]
    if matches!(database, Database::MigrationTest) {
        static TEST_KEY: std::sync::OnceLock<std::sync::Mutex<Option<String>>> =
            std::sync::OnceLock::new();
        let key_slot = TEST_KEY.get_or_init(|| std::sync::Mutex::new(None));
        let mut key = key_slot
            .lock()
            .map_err(|_| "secure_credential_store_unavailable")?;
        if let Some(existing) = key.as_ref() {
            return Ok(existing.clone());
        }
        if !allow_create {
            return Err("database_key_missing_recovery_required".to_owned());
        }
        let mut bytes = [0_u8; 32];
        getrandom(&mut bytes).map_err(|_| "secure_random_unavailable")?;
        let generated = encode_hex(&bytes);
        *key = Some(generated.clone());
        return Ok(generated);
    }
    let cache = DATABASE_KEY_CACHE.get_or_init(|| Mutex::new(HashMap::new()));
    cached_database_key(cache, database.key_id(), || {
        match read_secure_credential(database.key_id())? {
            Some(key) if valid_key(&key) => Ok(key),
            Some(_) => Err("invalid_database_key_in_secure_store".to_owned()),
            None => {
                if !allow_create {
                    return Err("database_key_missing_recovery_required".to_owned());
                }
                let mut bytes = [0_u8; 32];
                getrandom(&mut bytes).map_err(|_| "secure_random_unavailable".to_owned())?;
                let key = encode_hex(&bytes);
                write_secure_credential(database.key_id(), &key)?;
                Ok(key)
            }
        }
    })
}

fn cached_database_key(
    cache: &Mutex<HashMap<&'static str, String>>,
    key_id: &'static str,
    load: impl FnOnce() -> Result<String, String>,
) -> Result<String, String> {
    // Keyring access can prompt on macOS. Keep each database key in process
    // memory so normal operations do not re-query the credential store.
    let mut keys = cache
        .lock()
        .map_err(|_| "secure_credential_store_unavailable".to_owned())?;
    if let Some(key) = keys.get(key_id) {
        return Ok(key.clone());
    }
    let key = load()?;
    if !valid_key(&key) {
        return Err("invalid_database_key_in_secure_store".to_owned());
    }
    keys.insert(key_id, key.clone());
    Ok(key)
}

fn valid_key(key: &str) -> bool {
    key.len() == 64 && key.bytes().all(|byte| byte.is_ascii_hexdigit())
}

fn encode_hex(bytes: &[u8]) -> String {
    const HEX: &[u8; 16] = b"0123456789abcdef";
    let mut encoded = String::with_capacity(bytes.len() * 2);
    for byte in bytes {
        encoded.push(HEX[(byte >> 4) as usize] as char);
        encoded.push(HEX[(byte & 0x0f) as usize] as char);
    }
    encoded
}

/// Open an SQLCipher database with a 256-bit key kept only in the OS store.
/// This does not migrate an existing plaintext file or silently replace it.
pub(crate) fn open_encrypted(path: &Path, database: Database) -> Result<Connection, String> {
    if let Some(parent) = path.parent() {
        fs::create_dir_all(parent).map_err(|_| "database_directory_unavailable".to_owned())?;
        set_private_directory(parent)?;
    }

    let key = database_key(database, !path.exists())?;
    let connection = Connection::open(path).map_err(|_| "database_open_failed".to_owned())?;
    connection
        .execute_batch(&format!("PRAGMA key = \"x'{key}'\";"))
        .map_err(|_| "database_key_rejected".to_owned())?;
    connection
        .query_row("SELECT count(*) FROM sqlite_master", [], |row| {
            row.get::<_, i64>(0)
        })
        .map_err(|_| "database_key_rejected_or_corrupt".to_owned())?;
    connection
        .busy_timeout(Duration::from_secs(10))
        .map_err(|_| "database_configuration_failed".to_owned())?;
    connection
        .execute_batch(
            "PRAGMA cipher_memory_security = ON;
             PRAGMA foreign_keys = ON;
             PRAGMA secure_delete = ON;
             PRAGMA temp_store = MEMORY;
             PRAGMA journal_mode = WAL;",
        )
        .map_err(|_| "database_configuration_failed".to_owned())?;
    set_private_file(path)?;
    Ok(connection)
}

/// Create and verify both encrypted copies, then retire plaintext while
/// holding the same lock used by legacy Python database owners.
pub(crate) fn migrate_plaintext_database(
    source: &Path,
    destination: &Path,
    recovery: &Path,
    database: Database,
) -> Result<(), String> {
    if source == destination || source == recovery || destination == recovery {
        return Err("database_migration_paths_invalid".to_owned());
    }
    if let Some(parent) = destination.parent() {
        fs::create_dir_all(parent).map_err(|_| "database_directory_unavailable".to_owned())?;
        set_private_directory(parent)?;
    }
    if let Some(parent) = recovery.parent() {
        fs::create_dir_all(parent).map_err(|_| "database_directory_unavailable".to_owned())?;
        set_private_directory(parent)?;
    }
    let lock_path = destination.with_extension("step7-migration.lock");
    let lock = fs::OpenOptions::new()
        .create(true)
        .read(true)
        .write(true)
        .open(&lock_path)
        .map_err(|_| "database_migration_lock_failed".to_owned())?;
    set_private_file(&lock_path)?;
    lock.lock_exclusive()
        .map_err(|_| "database_migration_lock_failed".to_owned())?;

    if source.is_file() {
        migrate_plaintext_database_locked(source, destination, recovery, database)?;
    } else if source.exists() {
        return Err("database_migration_paths_invalid".to_owned());
    }

    let key = database_key(database, false)?;
    verify_keyed_integrity(destination, &key)?;
    verify_keyed_integrity(recovery, &key)?;
    if source.exists() {
        fs::remove_file(source).map_err(|_| "legacy_database_retirement_failed".to_owned())?;
    }
    for suffix in ["-wal", "-shm"] {
        let mut sidecar = source.as_os_str().to_os_string();
        sidecar.push(suffix);
        let _ = fs::remove_file(PathBuf::from(sidecar));
    }
    Ok(())
}

fn migrate_plaintext_database_locked(
    source: &Path,
    destination: &Path,
    recovery: &Path,
    database: Database,
) -> Result<(), String> {
    if !source.is_file() {
        return Err("database_migration_paths_invalid".to_owned());
    }
    let destination_stage = stage_path(destination);
    let recovery_stage = stage_path(recovery);
    // The plaintext source is still present and is fingerprinted below, so it
    // is authoritative for recovery. Permit a new OS-backed key when an
    // earlier migration left encrypted files but lost their credential (for
    // example, a previous build used a volatile/mock keyring). Those files are
    // quarantined by ensure_export if the new key cannot validate them.
    let key = database_key(database, true)?;

    let source_fingerprint = {
        let source_db = open_plaintext_source(source)?;
        verify_integrity(&source_db)?;
        database_fingerprint(&source_db)?
    };

    {
        let source_db = open_plaintext_source(source)?;
        ensure_export(&source_db, &destination_stage, &key)?;
    }
    {
        let source_db = open_plaintext_source(source)?;
        ensure_export(&source_db, &recovery_stage, &key)?;
    }
    {
        let source_db = open_plaintext_source(source)?;
        verify_integrity(&source_db)?;
        if database_fingerprint(&source_db)? != source_fingerprint {
            return Err("database_source_changed_during_migration".to_owned());
        }
    }
    verify_export(&destination_stage, &key, &source_fingerprint)?;
    verify_export(&recovery_stage, &key, &source_fingerprint)?;

    // A previous plaintext build can leave a stale copy after the encrypted
    // store is already authoritative. Preserve that exact source as an
    // encrypted conflict recovery file, merge its rows into the encrypted
    // database, and retire plaintext only after both operations verify.
    if destination.exists()
        && verify_export(destination, &key, &source_fingerprint).is_err()
        && verify_keyed_integrity(destination, &key).is_ok()
    {
        archive_plaintext_source(source, recovery, &source_fingerprint, &key)?;
        merge_plaintext_into_encrypted(source, destination, &key)?;
        verify_keyed_integrity(destination, &key)?;
        retire_plaintext_source(source)?;
        for stage in [&destination_stage, &recovery_stage] {
            if stage.exists() {
                fs::remove_file(stage)
                    .map_err(|_| "database_migration_stage_cleanup_failed".to_owned())?;
            }
        }
        return Ok(());
    }

    for target in [destination, recovery] {
        if target.exists() && verify_export(target, &key, &source_fingerprint).is_err() {
            if verify_keyed_integrity(target, &key).is_ok() {
                if target == destination {
                    return Err(
                        "database_migration_existing_export_conflicts_with_source".to_owned()
                    );
                }
                continue;
            }
            quarantine_unreadable_export(target)?;
        }
    }
    promote_stage(&destination_stage, destination)?;
    promote_stage(&recovery_stage, recovery)?;
    verify_export(destination, &key, &source_fingerprint)?;
    verify_export(recovery, &key, &source_fingerprint)?;
    for stage in [&destination_stage, &recovery_stage] {
        if stage.exists() {
            fs::remove_file(stage)
                .map_err(|_| "database_migration_stage_cleanup_failed".to_owned())?;
        }
    }
    Ok(())
}

fn archive_plaintext_source(
    source: &Path,
    recovery: &Path,
    fingerprint: &[(String, i64, String)],
    key: &str,
) -> Result<PathBuf, String> {
    let recovery_root = recovery
        .parent()
        .ok_or_else(|| "invalid_backup_path".to_owned())?
        .join("conflicts");
    fs::create_dir_all(&recovery_root).map_err(|_| "backup_directory_unavailable".to_owned())?;
    set_private_directory(&recovery_root)?;
    let name = recovery
        .file_name()
        .ok_or_else(|| "invalid_backup_path".to_owned())?
        .to_string_lossy();
    let archive = recovery_root.join(format!(
        "{name}.source-{}.sqlite",
        fingerprint_digest(fingerprint)
    ));
    if !archive.is_file() || verify_export(&archive, key, fingerprint).is_err() {
        let stage = stage_path(&archive);
        if stage.exists() && verify_export(&stage, key, fingerprint).is_err() {
            quarantine_unreadable_export(&stage)?;
        }
        let source_db = open_plaintext_source(source)?;
        ensure_export(&source_db, &stage, key)?;
        verify_export(&stage, key, fingerprint)?;
        promote_stage(&stage, &archive)?;
        verify_export(&archive, key, fingerprint)?;
    }
    Ok(archive)
}

fn fingerprint_digest(fingerprint: &[(String, i64, String)]) -> String {
    let mut digest = Sha256::new();
    for (table, rows, hash) in fingerprint {
        digest.update((table.len() as u64).to_be_bytes());
        digest.update(table.as_bytes());
        digest.update(rows.to_be_bytes());
        digest.update(hash.as_bytes());
    }
    encode_hex(&digest.finalize())
}

fn retire_plaintext_source(source: &Path) -> Result<(), String> {
    if source.exists() {
        fs::remove_file(source).map_err(|_| "legacy_database_retirement_failed".to_owned())?;
    }
    for suffix in ["-wal", "-shm"] {
        let mut sidecar = source.as_os_str().to_os_string();
        sidecar.push(suffix);
        let _ = fs::remove_file(PathBuf::from(sidecar));
    }
    Ok(())
}

fn merge_plaintext_into_encrypted(
    source: &Path,
    destination: &Path,
    key: &str,
) -> Result<(), String> {
    let db = Connection::open(destination).map_err(|_| "database_open_failed".to_owned())?;
    db.execute_batch(&format!("PRAGMA key = \"x'{key}'\";"))
        .map_err(|_| "database_key_rejected".to_owned())?;
    db.busy_timeout(Duration::from_secs(10))
        .map_err(|_| "database_configuration_failed".to_owned())?;
    db.execute(
        "ATTACH DATABASE ?1 AS step7_source KEY ?2",
        params![source.to_string_lossy().as_ref(), ""],
    )
    .map_err(|_| "database_merge_source_attach_failed".to_owned())?;
    let tables = {
        let mut statement = db
            .prepare("SELECT name, COALESCE(sql,'') FROM step7_source.sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")
            .map_err(|_| "database_merge_schema_unreadable".to_owned())?;
        let rows = statement
            .query_map([], |row| {
                Ok((row.get::<_, String>(0)?, row.get::<_, String>(1)?))
            })
            .map_err(|_| "database_merge_schema_unreadable".to_owned())?
            .collect::<Result<Vec<_>, _>>()
            .map_err(|_| "database_merge_schema_unreadable".to_owned())?;
        rows
    };
    let virtual_tables = tables
        .iter()
        .filter(|(_, sql)| {
            sql.trim_start()
                .to_ascii_lowercase()
                .starts_with("create virtual table")
        })
        .map(|(name, _)| name.clone())
        .collect::<Vec<_>>();

    db.execute_batch("BEGIN IMMEDIATE")
        .map_err(|_| "database_merge_begin_failed".to_owned())?;
    let merge_result = (|| {
        for (table, _) in &tables {
            if virtual_tables.iter().any(|virtual_table| {
                table == virtual_table || table.starts_with(&format!("{virtual_table}_"))
            }) {
                continue;
            }
            let quoted_table = quote_identifier(table);
            let destination_exists: bool = db
                .query_row(
                    "SELECT EXISTS(SELECT 1 FROM main.sqlite_master WHERE type='table' AND name=?1)",
                    [table],
                    |row| row.get(0),
                )
                .map_err(|_| "database_merge_schema_unreadable".to_owned())?;
            if !destination_exists {
                return Err("database_merge_schema_conflict".to_owned());
            }
            let source_columns = table_columns(&db, "step7_source", table)?;
            let destination_columns = table_columns(&db, "main", table)?;
            if source_columns.is_empty()
                || source_columns
                    .iter()
                    .any(|(name, _)| !destination_columns.iter().any(|(other, _)| other == name))
            {
                return Err("database_merge_schema_conflict".to_owned());
            }
            let columns = source_columns
                .iter()
                .map(|(name, _)| quote_identifier(name))
                .collect::<Vec<_>>();
            let column_list = columns.join(", ");
            let primary_key = source_columns
                .iter()
                .filter(|(_, position)| *position > 0)
                .collect::<Vec<_>>();
            let sql = if primary_key.is_empty() {
                let equality = columns
                    .iter()
                    .map(|column| format!("dst.{column} IS src.{column}"))
                    .collect::<Vec<_>>()
                    .join(" AND ");
                format!(
                    "INSERT INTO main.{quoted_table} ({column_list}) \
                     SELECT {column_list} FROM step7_source.{quoted_table} AS src \
                     WHERE NOT EXISTS (SELECT 1 FROM main.{quoted_table} AS dst WHERE {equality})"
                )
            } else {
                let key_columns = primary_key
                    .iter()
                    .map(|(name, _)| quote_identifier(name))
                    .collect::<Vec<_>>();
                let update = source_columns
                    .iter()
                    .filter(|(name, _)| !primary_key.iter().any(|(key, _)| key == name))
                    .map(|(name, _)| {
                        let quoted = quote_identifier(name);
                        format!("{quoted}=excluded.{quoted}")
                    })
                    .collect::<Vec<_>>();
                let action = if update.is_empty() {
                    "DO NOTHING".to_owned()
                } else {
                    format!("DO UPDATE SET {}", update.join(", "))
                };
                format!(
                    "INSERT INTO main.{quoted_table} ({column_list}) \
                     SELECT {column_list} FROM step7_source.{quoted_table} WHERE 1 \
                     ON CONFLICT ({}) {action}",
                    key_columns.join(", ")
                )
            };
            db.execute(&sql, [])
                .map_err(|_| "database_merge_write_failed".to_owned())?;
        }
        Ok(())
    })();
    if merge_result.is_err() {
        let _ = db.execute_batch("ROLLBACK");
        return merge_result;
    }
    db.execute_batch("COMMIT")
        .map_err(|_| "database_merge_commit_failed".to_owned())?;
    db.execute_batch("PRAGMA wal_checkpoint(TRUNCATE);")
        .map_err(|_| "database_checkpoint_failed".to_owned())?;
    verify_integrity(&db)
}

fn table_columns(db: &Connection, schema: &str, table: &str) -> Result<Vec<(String, i64)>, String> {
    let quoted_table = quote_identifier(table);
    let mut statement = db
        .prepare(&format!("PRAGMA {schema}.table_info({quoted_table})"))
        .map_err(|_| "database_merge_schema_unreadable".to_owned())?;
    let columns = statement
        .query_map([], |row| {
            Ok((row.get::<_, String>(1)?, row.get::<_, i64>(5)?))
        })
        .map_err(|_| "database_merge_schema_unreadable".to_owned())?
        .collect::<Result<Vec<_>, _>>()
        .map_err(|_| "database_merge_schema_unreadable".to_owned())?;
    Ok(columns)
}

fn quote_identifier(value: &str) -> String {
    format!("\"{}\"", value.replace('"', "\"\""))
}

fn open_plaintext_source(path: &Path) -> Result<Connection, String> {
    let db = Connection::open_with_flags(
        path,
        OpenFlags::SQLITE_OPEN_READ_WRITE | OpenFlags::SQLITE_OPEN_NO_MUTEX,
    )
    .map_err(|_| "legacy_database_open_failed".to_owned())?;
    db.busy_timeout(Duration::from_secs(10))
        .map_err(|_| "legacy_database_open_failed".to_owned())?;
    Ok(db)
}

fn stage_path(target: &Path) -> PathBuf {
    let name = target.file_name().unwrap_or_default().to_string_lossy();
    target.with_file_name(format!(".{name}.step7-staging"))
}

fn has_sqlite_artifacts(path: &Path) -> bool {
    if path.exists() {
        return true;
    }
    for suffix in ["-wal", "-shm"] {
        let mut sidecar = path.as_os_str().to_os_string();
        sidecar.push(suffix);
        if PathBuf::from(sidecar).exists() {
            return true;
        }
    }
    false
}

fn ensure_export(source: &Connection, target: &Path, key: &str) -> Result<(), String> {
    if target.exists() {
        if verify_keyed_integrity(target, key).is_ok() {
            return Ok(());
        }
        quarantine_unreadable_export(target)?;
    }
    if !target.exists() {
        fs::OpenOptions::new()
            .write(true)
            .create_new(true)
            .open(target)
            .map_err(|_| "database_export_stage_create_failed".to_owned())?;
        set_private_file(target)?;
    }
    let key_literal = format!("x'{key}'");
    source
        .execute(
            "ATTACH DATABASE ?1 AS step7_encrypted KEY ?2",
            params![target.to_string_lossy().as_ref(), key_literal],
        )
        .map_err(|error| format!("database_export_attach_failed: {error}"))?;
    let export_result = source
        .execute_batch("SELECT sqlcipher_export('step7_encrypted');")
        .map_err(|_| "database_export_failed".to_owned());
    let detach_result = source
        .execute_batch("DETACH DATABASE step7_encrypted")
        .map_err(|_| "database_export_detach_failed".to_owned());
    export_result?;
    detach_result?;
    set_private_file(target)?;
    Ok(())
}

/// Retain an unreadable encrypted artifact instead of replacing or deleting it.
fn quarantine_unreadable_export(target: &Path) -> Result<(), String> {
    let name = target
        .file_name()
        .ok_or_else(|| "database_migration_stage_unrecoverable".to_owned())?
        .to_string_lossy();
    let mut quarantine = target.with_file_name(format!("{name}.step7-unreadable"));
    let mut suffix = 1_u32;
    while quarantine.exists() {
        quarantine = target.with_file_name(format!("{name}.step7-unreadable-{suffix}"));
        suffix = suffix.saturating_add(1);
        if suffix == u32::MAX && quarantine.exists() {
            return Err("database_migration_stage_unrecoverable".to_owned());
        }
    }
    fs::rename(target, &quarantine)
        .map_err(|_| "database_migration_stage_unrecoverable".to_owned())?;
    for suffix in ["-wal", "-shm"] {
        let mut sidecar = target.as_os_str().to_os_string();
        sidecar.push(suffix);
        let sidecar = PathBuf::from(sidecar);
        if sidecar.exists() {
            let mut quarantine_sidecar = quarantine.as_os_str().to_os_string();
            quarantine_sidecar.push(suffix);
            fs::rename(sidecar, PathBuf::from(quarantine_sidecar))
                .map_err(|_| "database_migration_stage_unrecoverable".to_owned())?;
        }
    }
    Ok(())
}

fn promote_stage(stage: &Path, target: &Path) -> Result<(), String> {
    if target.exists() {
        return Ok(());
    }
    if !stage.is_file() {
        return Err("database_migration_stage_missing".to_owned());
    }
    fs::rename(stage, target).map_err(|_| "database_migration_promote_failed".to_owned())?;
    set_private_file(target)
}

fn verify_export(path: &Path, key: &str, expected: &[(String, i64, String)]) -> Result<(), String> {
    let db = Connection::open(path).map_err(|_| "encrypted_database_open_failed".to_owned())?;
    db.execute_batch(&format!("PRAGMA key = \"x'{key}'\";"))
        .map_err(|_| "encrypted_database_key_rejected".to_owned())?;
    verify_integrity(&db)?;
    let actual = database_fingerprint(&db)?;
    if &actual != expected {
        return Err("database_migration_verification_failed".to_owned());
    }
    db.execute_batch("PRAGMA wal_checkpoint(TRUNCATE);")
        .map_err(|_| "database_checkpoint_failed".to_owned())?;
    drop(db);
    for suffix in ["-wal", "-shm"] {
        let mut sidecar = path.as_os_str().to_os_string();
        sidecar.push(suffix);
        let _ = fs::remove_file(PathBuf::from(sidecar));
    }
    set_private_file(path)
}

fn verify_keyed_integrity(path: &Path, key: &str) -> Result<(), String> {
    let db = Connection::open(path).map_err(|_| "encrypted_database_open_failed".to_owned())?;
    db.execute_batch(&format!("PRAGMA key = \"x'{key}'\";"))
        .map_err(|_| "encrypted_database_key_rejected".to_owned())?;
    verify_integrity(&db)
}

fn verify_integrity(db: &Connection) -> Result<(), String> {
    let mut statement = db
        .prepare("PRAGMA integrity_check")
        .map_err(|_| "database_integrity_check_failed".to_owned())?;
    let rows = statement
        .query_map([], |row| row.get::<_, String>(0))
        .map_err(|_| "database_integrity_check_failed".to_owned())?;
    let results = rows
        .collect::<Result<Vec<_>, _>>()
        .map_err(|_| "database_integrity_check_failed".to_owned())?;
    if results.len() != 1 || results.first().map(String::as_str) != Some("ok") {
        return Err("database_corrupt_or_integrity_check_failed".to_owned());
    }
    Ok(())
}

fn database_fingerprint(db: &Connection) -> Result<Vec<(String, i64, String)>, String> {
    let mut statement = db
        .prepare("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")
        .map_err(|_| "database_schema_unreadable".to_owned())?;
    let tables = statement
        .query_map([], |row| row.get::<_, String>(0))
        .map_err(|_| "database_schema_unreadable".to_owned())?
        .collect::<Result<Vec<_>, _>>()
        .map_err(|_| "database_schema_unreadable".to_owned())?;
    let mut fingerprint = Vec::with_capacity(tables.len());
    for table in tables {
        let quoted = table.replace('"', "\"\"");
        let schema: String = db
            .query_row(
                "SELECT COALESCE(sql,'') FROM sqlite_master WHERE type='table' AND name=?1",
                [&table],
                |row| row.get(0),
            )
            .map_err(|_| "database_schema_unreadable")?;
        let mut rows = db
            .prepare(&format!("SELECT * FROM \"{quoted}\""))
            .map_err(|_| "database_verification_failed".to_owned())?;
        let mut cursor = rows
            .query([])
            .map_err(|_| "database_verification_failed".to_owned())?;
        let mut hasher = Sha256::new();
        hasher.update((schema.len() as u64).to_be_bytes());
        hasher.update(schema.as_bytes());
        let mut count = 0_i64;
        while let Some(row) = cursor
            .next()
            .map_err(|_| "database_verification_failed".to_owned())?
        {
            count += 1;
            hasher.update([0xff]);
            for column in 0..row.as_ref().column_count() {
                let value = row
                    .get_ref(column)
                    .map_err(|_| "database_verification_failed".to_owned())?;
                match value {
                    rusqlite::types::ValueRef::Null => hasher.update([0]),
                    rusqlite::types::ValueRef::Integer(value) => {
                        hasher.update([1]);
                        hasher.update(value.to_be_bytes());
                    }
                    rusqlite::types::ValueRef::Real(value) => {
                        hasher.update([2]);
                        hasher.update(value.to_bits().to_be_bytes());
                    }
                    rusqlite::types::ValueRef::Text(value) => {
                        hasher.update([3]);
                        hasher.update((value.len() as u64).to_be_bytes());
                        hasher.update(value);
                    }
                    rusqlite::types::ValueRef::Blob(value) => {
                        hasher.update([4]);
                        hasher.update((value.len() as u64).to_be_bytes());
                        hasher.update(value);
                    }
                }
            }
        }
        let digest = encode_hex(&hasher.finalize());
        fingerprint.push((table, count, digest));
    }
    Ok(fingerprint)
}

#[cfg(unix)]
fn set_private_directory(path: &Path) -> Result<(), String> {
    use std::os::unix::fs::PermissionsExt;
    fs::set_permissions(path, fs::Permissions::from_mode(0o700))
        .map_err(|_| "database_permissions_failed".to_owned())
}

#[cfg(not(unix))]
fn set_private_directory(_path: &Path) -> Result<(), String> {
    Ok(())
}

#[cfg(unix)]
fn set_private_file(path: &Path) -> Result<(), String> {
    use std::os::unix::fs::PermissionsExt;
    fs::set_permissions(path, fs::Permissions::from_mode(0o600))
        .map_err(|_| "database_permissions_failed".to_owned())
}

#[cfg(not(unix))]
fn set_private_file(_path: &Path) -> Result<(), String> {
    Ok(())
}

#[cfg(test)]
mod storage_tests {
    use super::*;

    #[test]
    fn database_key_cache_loads_each_key_once_per_process() {
        use std::sync::atomic::{AtomicUsize, Ordering};

        let cache = Mutex::new(HashMap::new());
        let loads = AtomicUsize::new(0);
        let load = || {
            loads.fetch_add(1, Ordering::SeqCst);
            Ok("ab".repeat(32))
        };

        let first = cached_database_key(&cache, "memory-v1", load).unwrap();
        let second = cached_database_key(&cache, "memory-v1", || {
            loads.fetch_add(1, Ordering::SeqCst);
            Ok("cd".repeat(32))
        })
        .unwrap();

        assert_eq!(first, second);
        assert_eq!(loads.load(Ordering::SeqCst), 1);
    }

    fn scratch_dir() -> PathBuf {
        let path = std::env::temp_dir().join(format!("tara-step7-{}", uuid::Uuid::new_v4()));
        fs::create_dir_all(&path).unwrap();
        path
    }

    #[test]
    fn migration_resumes_verifies_retires_and_rejects_corrupt_source() {
        let root = scratch_dir();
        let source = root.join("legacy.sqlite");
        let destination = root.join("secure/live.sqlite");
        let recovery = root.join("secure/recovery.sqlite");
        fs::create_dir_all(destination.parent().unwrap()).unwrap();
        {
            let db = Connection::open(&source).unwrap();
            db.execute_batch(
                "CREATE TABLE records(id INTEGER PRIMARY KEY, value TEXT NOT NULL);
                 INSERT INTO records(value) VALUES ('alpha'), ('beta'), ('gamma');",
            )
            .unwrap();
        }

        let key = database_key(Database::MigrationTest, true).unwrap();
        let plaintext = Connection::open(&source).unwrap();
        let expected = database_fingerprint(&plaintext).unwrap();
        let destination_stage = stage_path(&destination);
        ensure_export(&plaintext, &destination_stage, &key).unwrap();
        drop(plaintext);

        // A valid destination stage simulates a crash halfway through migration.
        migrate_plaintext_database(&source, &destination, &recovery, Database::MigrationTest)
            .unwrap();
        assert!(
            !source.exists(),
            "plaintext source is retired only after verification"
        );
        assert!(verify_export(&destination, &key, &expected).is_ok());
        assert!(verify_export(&recovery, &key, &expected).is_ok());
        assert!(!fs::read(&destination)
            .unwrap()
            .starts_with(b"SQLite format 3\0"));

        // A mismatched or unreadable prior encrypted artifact is retained
        // before a replacement is exported from the still-present plaintext.
        let mismatch = root.join("secure/mismatch.sqlite");
        let mismatch_quarantine = root.join("secure/mismatch.sqlite.step7-unreadable");
        fs::write(&mismatch, b"unreadable encrypted artifact").unwrap();
        let mismatch_source = root.join("mismatch-source.sqlite");
        let source_db = Connection::open(&mismatch_source).unwrap();
        source_db
            .execute_batch(
                "CREATE TABLE records(id INTEGER PRIMARY KEY, value TEXT NOT NULL);
                 INSERT INTO records(value) VALUES ('alpha'), ('beta'), ('gamma');",
            )
            .unwrap();
        ensure_export(&source_db, &mismatch, &key).unwrap();
        assert!(mismatch_quarantine.is_file());
        assert!(verify_export(&mismatch, &key, &expected).is_ok());
        drop(source_db);

        // Startup after source retirement verifies the encrypted live/recovery pair.
        migrate_plaintext_database(&source, &destination, &recovery, Database::MigrationTest)
            .unwrap();

        let corrupt_source = root.join("corrupt.sqlite");
        fs::write(&corrupt_source, b"not a sqlite database").unwrap();
        let corrupt_live = root.join("secure/corrupt-live.sqlite");
        let corrupt_recovery = root.join("secure/corrupt-recovery.sqlite");
        assert!(migrate_plaintext_database(
            &corrupt_source,
            &corrupt_live,
            &corrupt_recovery,
            Database::MigrationTest,
        )
        .is_err());
        assert!(corrupt_source.exists(), "unreadable plaintext is retained");
        assert!(!corrupt_live.exists());
        assert!(!corrupt_recovery.exists());

        let _ = fs::remove_dir_all(root);
    }

    #[test]
    fn divergent_plaintext_merges_into_encrypted_live_and_keeps_recovery_copies() {
        let root = scratch_dir();
        let source = root.join("legacy.sqlite");
        let destination = root.join("secure/live.sqlite");
        let recovery = root.join("backups/step7/live.sqlite");
        fs::create_dir_all(destination.parent().unwrap()).unwrap();
        fs::create_dir_all(recovery.parent().unwrap()).unwrap();
        {
            let db = Connection::open(&source).unwrap();
            db.execute_batch(
                "CREATE TABLE records(id INTEGER PRIMARY KEY, value TEXT NOT NULL);
                 INSERT INTO records VALUES (1, 'legacy-newer'), (2, 'legacy-only');",
            )
            .unwrap();
        }
        let key = database_key(Database::MigrationTest, true).unwrap();
        let original_live = root.join("original-live.sqlite");
        {
            let db = Connection::open(&original_live).unwrap();
            db.execute_batch(
                "CREATE TABLE records(id INTEGER PRIMARY KEY, value TEXT NOT NULL);
                 INSERT INTO records VALUES (1, 'encrypted-older'), (3, 'encrypted-only');",
            )
            .unwrap();
        }
        let original_db = Connection::open(&original_live).unwrap();
        let original_fingerprint = database_fingerprint(&original_db).unwrap();
        ensure_export(&original_db, &destination, &key).unwrap();
        ensure_export(&original_db, &recovery, &key).unwrap();
        drop(original_db);
        let source_db = Connection::open(&source).unwrap();
        let source_fingerprint = database_fingerprint(&source_db).unwrap();
        drop(source_db);

        migrate_plaintext_database(&source, &destination, &recovery, Database::MigrationTest)
            .unwrap();

        assert!(!source.exists());
        let live = Connection::open(&destination).unwrap();
        live.execute_batch(&format!("PRAGMA key = \"x'{key}'\";"))
            .unwrap();
        let rows = live
            .prepare("SELECT id, value FROM records ORDER BY id")
            .unwrap()
            .query_map([], |row| {
                Ok((row.get::<_, i64>(0)?, row.get::<_, String>(1)?))
            })
            .unwrap()
            .collect::<Result<Vec<_>, _>>()
            .unwrap();
        assert_eq!(
            rows,
            vec![
                (1, "legacy-newer".to_owned()),
                (2, "legacy-only".to_owned()),
                (3, "encrypted-only".to_owned()),
            ]
        );
        assert!(verify_export(&recovery, &key, &original_fingerprint).is_ok());
        let archive_dir = recovery.parent().unwrap().join("conflicts");
        let archives = fs::read_dir(&archive_dir)
            .unwrap()
            .collect::<Result<Vec<_>, _>>()
            .unwrap();
        assert_eq!(archives.len(), 1);
        assert!(verify_export(&archives[0].path(), &key, &source_fingerprint).is_ok());

        migrate_plaintext_database(&source, &destination, &recovery, Database::MigrationTest)
            .unwrap();
        let reopened = Connection::open(&destination).unwrap();
        reopened
            .execute_batch(&format!("PRAGMA key = \"x'{key}'\";"))
            .unwrap();
        let retained: i64 = reopened
            .query_row(
                "SELECT count(*) FROM records WHERE id IN (2,3)",
                [],
                |row| row.get(0),
            )
            .unwrap();
        assert_eq!(retained, 2);
        let _ = fs::remove_dir_all(root);
    }

    #[cfg(target_os = "macos")]
    #[test]
    fn macos_keychain_round_trip() {
        let service = format!("com.tara.desktop.step7-test.{}", uuid::Uuid::new_v4());
        let account = "database-key-probe";
        let secret = "ab".repeat(32);
        security_framework::passwords::set_generic_password(&service, account, secret.as_bytes())
            .unwrap();
        assert_eq!(
            security_framework::passwords::get_generic_password(&service, account).unwrap(),
            secret.as_bytes()
        );
        security_framework::passwords::delete_generic_password(&service, account).unwrap();
        assert!(security_framework::passwords::get_generic_password(&service, account).is_err());
    }

    #[cfg(windows)]
    #[test]
    fn windows_credential_manager_round_trip() {
        let service = format!("com.tarasi.desktop.step7-test.{}", uuid::Uuid::new_v4());
        let entry = Entry::new(&service, "database-key-probe").unwrap();
        entry.set_password(&"ab".repeat(32)).unwrap();
        assert_eq!(entry.get_password().unwrap(), "ab".repeat(32));
        entry.delete_credential().unwrap();
        assert!(matches!(entry.get_password(), Err(keyring::Error::NoEntry)));
    }
}
