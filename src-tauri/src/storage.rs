//! Rust-owned SQLCipher connections and OS-backed database keys.
//!
//! The Python worker must not receive this key or open these files. In Tauri
//! mode, all database calls use typed broker operations implemented here.

use fs2::FileExt;
use getrandom::getrandom;
#[cfg(not(target_os = "macos"))]
use keyring::Entry;
use pbkdf2::pbkdf2_hmac;
use rusqlite::{
    params, Connection, OpenFlags, OptionalExtension, Transaction, TransactionBehavior,
};
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::{
    collections::HashMap,
    io::Read,
    sync::{Mutex, OnceLock, RwLock},
    time::{Duration, SystemTime, UNIX_EPOCH},
};
use std::{
    fs,
    path::{Path, PathBuf},
};
use subtle::ConstantTimeEq;
use uuid::Uuid;

const KEY_SERVICE: &str = "com.tara.desktop.database";
const PENDING_EPISODE_OUTCOME: &str = "Tara was interrupted before finishing this reply.";
static SECURE_CREDENTIAL_CACHE: OnceLock<Mutex<HashMap<String, Option<String>>>> = OnceLock::new();

fn database_error(code: &'static str, error: impl std::fmt::Debug) -> &'static str {
    crate::diagnostic_record(
        "sqlite",
        "error",
        json!({
            "code":code, "message":crate::redact_diagnostic_text(&format!("{error:?}")),
            "backtrace":crate::redact_diagnostic_text(&std::backtrace::Backtrace::force_capture().to_string())
        }),
    );
    code
}

#[cfg(target_os = "macos")]
fn read_secure_credential_uncached(account: &str) -> Result<Option<String>, String> {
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
fn read_secure_credential_uncached(account: &str) -> Result<Option<String>, String> {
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
fn write_secure_credential_uncached(account: &str, value: &str) -> Result<(), String> {
    security_framework::passwords::set_generic_password(KEY_SERVICE, account, value.as_bytes())
        .map_err(|error| {
            eprintln!("Tara Keychain credential write failed for {account}: {error}");
            "secure_credential_store_unavailable".to_owned()
        })
}

#[cfg(target_os = "macos")]
fn delete_secure_credential_uncached(account: &str) -> Result<(), String> {
    match security_framework::passwords::delete_generic_password(KEY_SERVICE, account) {
        Ok(()) => Ok(()),
        Err(error) if error.code() == -25300 => Ok(()),
        Err(error) => {
            eprintln!("Tara Keychain credential delete failed for {account}: {error}");
            Err("secure_credential_store_unavailable".to_owned())
        }
    }
}

#[cfg(not(target_os = "macos"))]
fn delete_secure_credential_uncached(account: &str) -> Result<(), String> {
    let entry = Entry::new(KEY_SERVICE, account).map_err(|error| {
        eprintln!("Tara credential entry setup failed for {account}: {error}");
        "secure_credential_store_unavailable"
    })?;
    match entry.delete_credential() {
        Ok(()) | Err(keyring::Error::NoEntry) => Ok(()),
        Err(error) => {
            eprintln!("Tara credential delete failed for {account}: {error}");
            Err("secure_credential_store_unavailable".to_owned())
        }
    }
}

#[cfg(not(target_os = "macos"))]
fn write_secure_credential_uncached(account: &str, value: &str) -> Result<(), String> {
    let entry = Entry::new(KEY_SERVICE, account).map_err(|error| {
        eprintln!("Tara credential entry setup failed for {account}: {error}");
        "secure_credential_store_unavailable".to_owned()
    })?;
    entry.set_password(value).map_err(|error| {
        eprintln!("Tara credential write failed for {account}: {error}");
        "secure_credential_store_unavailable".to_owned()
    })
}

fn read_secure_credential(account: &str) -> Result<Option<String>, String> {
    let cache = SECURE_CREDENTIAL_CACHE.get_or_init(|| Mutex::new(HashMap::new()));
    let mut cache = cache
        .lock()
        .map_err(|_| "secure_credential_store_unavailable".to_owned())?;
    if let Some(value) = cache.get(account) {
        return Ok(value.clone());
    }
    let value = read_secure_credential_uncached(account)?;
    cache.insert(account.to_owned(), value.clone());
    Ok(value)
}

fn write_secure_credential(account: &str, value: &str) -> Result<(), String> {
    write_secure_credential_uncached(account, value)?;
    SECURE_CREDENTIAL_CACHE
        .get_or_init(|| Mutex::new(HashMap::new()))
        .lock()
        .map_err(|_| "secure_credential_store_unavailable".to_owned())?
        .insert(account.to_owned(), Some(value.to_owned()));
    Ok(())
}

fn delete_secure_credential(account: &str) -> Result<(), String> {
    delete_secure_credential_uncached(account)?;
    SECURE_CREDENTIAL_CACHE
        .get_or_init(|| Mutex::new(HashMap::new()))
        .lock()
        .map_err(|_| "secure_credential_store_unavailable".to_owned())?
        .remove(account);
    Ok(())
}

static DATABASE_KEY_CACHE: OnceLock<Mutex<HashMap<&'static str, String>>> = OnceLock::new();

pub(crate) fn data_root() -> Result<PathBuf, String> {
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

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum StorageProtection {
    Encrypted,
    Plaintext,
}

static STORAGE_MODE_LOCK: OnceLock<RwLock<()>> = OnceLock::new();

fn protection_path() -> Result<PathBuf, String> {
    Ok(data_root()?.join("storage-protection.json"))
}

fn database_paths(root: &Path, database: Database) -> Result<(PathBuf, PathBuf, PathBuf), String> {
    let (plain_name, encrypted_name, recovery_name) = match database {
        Database::Memory => ("memory.sqlite", "memory.sqlite", "memory.sqlite"),
        Database::VideoProjects => (
            "video-projects.sqlite",
            "video-projects.sqlite",
            "video-projects.sqlite",
        ),
        Database::MediaLibrary => (
            "media-library/library.sqlite3",
            "media-library/library.sqlite3",
            "media-library.library.sqlite3",
        ),
        #[cfg(test)]
        Database::MigrationTest => return Err("invalid_request".to_owned()),
    };
    Ok((
        root.join(plain_name),
        root.join("secure").join(encrypted_name),
        root.join("backups/storage-protection").join(recovery_name),
    ))
}

fn configured_protection() -> Result<Option<StorageProtection>, String> {
    let path = protection_path()?;
    match fs::read(&path) {
        Ok(bytes) => {
            let data: Value = serde_json::from_slice(&bytes)
                .map_err(|_| "storage_protection_config_invalid".to_owned())?;
            return match data.get("mode").and_then(Value::as_str) {
                Some("encrypted") => Ok(Some(StorageProtection::Encrypted)),
                Some("plaintext") => Ok(Some(StorageProtection::Plaintext)),
                _ => Err("storage_protection_config_invalid".to_owned()),
            };
        }
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => {}
        Err(_) => return Err("storage_protection_config_unavailable".to_owned()),
    }
    // Existing files do not imply the user has chosen a mode. In particular,
    // legacy encrypted databases must still be gated so the user can opt out
    // and have them safely decrypted before Tara starts opening them.
    Ok(None)
}

fn detected_existing_protection() -> Result<Option<StorageProtection>, String> {
    let root = data_root()?;
    let mut has_plain = false;
    let mut has_encrypted = false;
    for database in [
        Database::Memory,
        Database::VideoProjects,
        Database::MediaLibrary,
    ] {
        let (plain, encrypted, _) = database_paths(&root, database)?;
        has_plain |= has_sqlite_artifacts(&plain);
        has_encrypted |= has_sqlite_artifacts(&encrypted);
    }
    match (has_plain, has_encrypted) {
        (false, false) => Ok(None),
        (true, false) => Ok(Some(StorageProtection::Plaintext)),
        (false, true) => Ok(Some(StorageProtection::Encrypted)),
        // A missing mode file with both active forms present is ambiguous.
        // Stop instead of silently selecting one and risking data loss.
        (true, true) => Err("storage_transition_existing_data_conflict".to_owned()),
    }
}

pub(crate) fn protection_state() -> Result<Value, String> {
    let mode = configured_protection()?;
    let root = data_root()?;
    let mut encrypted_databases = Vec::new();
    let mut plaintext_databases = Vec::new();
    for (database, name) in [
        (Database::Memory, "memory"),
        (Database::VideoProjects, "video"),
        (Database::MediaLibrary, "media"),
    ] {
        let (plain, encrypted, _) = database_paths(&root, database)?;
        if has_sqlite_artifacts(&plain) {
            plaintext_databases.push(name);
        }
        if has_sqlite_artifacts(&encrypted) {
            encrypted_databases.push(name);
        }
    }
    Ok(json!({
        "mode": mode.map(|mode| match mode {
            StorageProtection::Encrypted => "encrypted",
            StorageProtection::Plaintext => "plaintext",
        }),
        "requires_choice": mode.is_none(),
        "databases": ["memory", "video", "media"],
        "encrypted_databases": encrypted_databases,
        "plaintext_databases": plaintext_databases
    }))
}

pub(crate) fn set_protection(mode: &str) -> Result<Value, String> {
    let requested = match mode {
        "encrypted" => StorageProtection::Encrypted,
        "plaintext" => StorageProtection::Plaintext,
        _ => return Err("invalid_request".to_owned()),
    };
    let lock = STORAGE_MODE_LOCK.get_or_init(|| RwLock::new(()));
    let _guard = lock
        .write()
        .map_err(|_| "storage_transition_unavailable".to_owned())?;
    let current = configured_protection()?;
    if let Some(current) = current {
        if current == requested {
            write_protection(requested)?;
            return Ok(protection_state()?);
        }
        match (current, requested) {
            (StorageProtection::Plaintext, StorageProtection::Encrypted) => {
                encrypt_all_databases()?
            }
            (StorageProtection::Encrypted, StorageProtection::Plaintext) => {
                decrypt_all_databases()?
            }
            _ => {}
        }
    } else {
        match (detected_existing_protection()?, requested) {
            (Some(StorageProtection::Encrypted), StorageProtection::Plaintext) => {
                decrypt_all_databases()?
            }
            (Some(StorageProtection::Plaintext), StorageProtection::Encrypted) => {
                encrypt_all_databases()?
            }
            (Some(_), _) | (None, _) => {}
        }
    }
    write_protection(requested)?;
    if requested == StorageProtection::Encrypted {
        retire_plaintext_databases()?;
    }
    Ok(protection_state()?)
}

pub(crate) fn export_database(database: &str, encrypted_export: bool) -> Result<Value, String> {
    let database = match database {
        "memory" => Database::Memory,
        "video" => Database::VideoProjects,
        "media" => Database::MediaLibrary,
        _ => return Err("invalid_request".to_owned()),
    };
    let lock = STORAGE_MODE_LOCK.get_or_init(|| RwLock::new(()));
    let _guard = lock
        .read()
        .map_err(|_| "storage_transition_unavailable".to_owned())?;
    let (source_path, protection) = active_database_path(database)?;
    let source = open_encrypted(&source_path, database)?;
    source
        .execute_batch("PRAGMA wal_checkpoint(TRUNCATE);")
        .map_err(|_| "database_checkpoint_failed")?;
    verify_integrity(&source)?;
    let fingerprint = database_fingerprint(&source)?;
    let export_mode = if encrypted_export {
        StorageProtection::Encrypted
    } else {
        StorageProtection::Plaintext
    };
    let target = data_root()?
        .join("temp/storage-exports")
        .join(format!("{}.sqlite", Uuid::new_v4()));
    if let Some(parent) = target.parent() {
        fs::create_dir_all(parent).map_err(|_| "database_export_stage_create_failed")?;
        set_private_directory(parent)?;
    }
    match (protection, export_mode) {
        (StorageProtection::Encrypted, StorageProtection::Encrypted)
        | (StorageProtection::Plaintext, StorageProtection::Plaintext) => {
            fs::copy(&source_path, &target).map_err(|_| "database_export_failed")?;
        }
        (_, StorageProtection::Encrypted) => {
            let key = database_key(database, true)?;
            ensure_export(&source, &target, &key)?;
            verify_export(&target, &key, &fingerprint)?;
        }
        (_, StorageProtection::Plaintext) => {
            export_plaintext(&source, &target)?;
            verify_plaintext_export(&target, &fingerprint)?;
        }
    }
    set_private_file(&target)?;
    let bytes = fs::read(&target).map_err(|_| "database_export_failed")?;
    fs::remove_file(&target).map_err(|_| "database_export_cleanup_failed")?;
    remove_database_sidecars(&target);
    let name = match database {
        Database::Memory => "tara-memory",
        Database::VideoProjects => "tara-video-projects",
        Database::MediaLibrary => "tara-media-library",
        #[cfg(test)]
        Database::MigrationTest => unreachable!(),
    };
    Ok(json!({
        "filename": format!("{name}-{}.sqlite", if encrypted_export { "encrypted" } else { "plaintext" }),
        "content_base64": base64::Engine::encode(&base64::engine::general_purpose::STANDARD, bytes),
        "encrypted": encrypted_export
    }))
}

fn write_protection(mode: StorageProtection) -> Result<(), String> {
    let path = protection_path()?;
    let parent = path.parent().ok_or("storage_directory_unavailable")?;
    fs::create_dir_all(parent).map_err(|_| "storage_directory_unavailable")?;
    set_private_directory(parent)?;
    let stage = stage_path(&path);
    let value = match mode {
        StorageProtection::Encrypted => "encrypted",
        StorageProtection::Plaintext => "plaintext",
    };
    fs::write(&stage, format!("{{\"version\":1,\"mode\":\"{value}\"}}\n"))
        .map_err(|_| "storage_protection_save_failed")?;
    set_private_file(&stage)?;
    fs::rename(&stage, &path).map_err(|_| "storage_protection_save_failed")?;
    set_private_file(&path)
}

fn active_database_path(database: Database) -> Result<(PathBuf, StorageProtection), String> {
    let mode = configured_protection()?.ok_or("storage_mode_choice_required")?;
    let root = data_root()?;
    let (plain, encrypted, _) = database_paths(&root, database)?;
    Ok((
        if mode == StorageProtection::Encrypted {
            encrypted
        } else {
            plain
        },
        mode,
    ))
}

fn encrypt_all_databases() -> Result<(), String> {
    let root = data_root()?;
    let mut staged = Vec::new();
    for database in [
        Database::Memory,
        Database::VideoProjects,
        Database::MediaLibrary,
    ] {
        let (plain, encrypted, recovery) = database_paths(&root, database)?;
        if !has_sqlite_artifacts(&plain) {
            continue;
        }
        if let Some(parent) = encrypted.parent() {
            fs::create_dir_all(parent).map_err(|_| "database_directory_unavailable")?;
        }
        if let Some(parent) = recovery.parent() {
            fs::create_dir_all(parent).map_err(|_| "backup_directory_unavailable")?;
            set_private_directory(parent)?;
        }
        let key = database_key(database, true)?;
        let source = open_plaintext_source(&plain)?;
        source
            .execute_batch("PRAGMA wal_checkpoint(TRUNCATE);")
            .map_err(|_| "database_checkpoint_failed")?;
        verify_integrity(&source)?;
        let fingerprint = database_fingerprint(&source)?;
        let destination_stage = stage_path(&encrypted);
        let recovery_stage = stage_path(&recovery);
        ensure_export(&source, &destination_stage, &key)?;
        ensure_export(&source, &recovery_stage, &key)?;
        verify_export(&destination_stage, &key, &fingerprint)?;
        verify_export(&recovery_stage, &key, &fingerprint)?;
        staged.push((
            destination_stage,
            encrypted,
            recovery_stage,
            recovery,
            key,
            fingerprint,
        ));
    }

    for (destination_stage, destination, recovery_stage, recovery, key, fingerprint) in staged {
        promote_verified_stage(&recovery_stage, &recovery, &key, &fingerprint)?;
        promote_verified_stage(&destination_stage, &destination, &key, &fingerprint)?;
    }
    Ok(())
}

fn promote_verified_stage(
    stage: &Path,
    target: &Path,
    key: &str,
    fingerprint: &[(String, i64, String)],
) -> Result<(), String> {
    if target.exists() {
        if verify_export(target, key, fingerprint).is_ok() {
            if stage.exists() {
                fs::remove_file(stage).map_err(|_| "database_migration_stage_cleanup_failed")?;
            }
            return Ok(());
        }
        archive_encrypted_conflict(target, key)?;
        fs::remove_file(target).map_err(|_| "storage_transition_existing_data_conflict")?;
        remove_database_sidecars(target);
    }
    promote_stage(stage, target)?;
    verify_export(target, key, fingerprint)
}

fn archive_encrypted_conflict(target: &Path, key: &str) -> Result<(), String> {
    let db = open_keyed_database(target, key)?;
    db.execute_batch("PRAGMA wal_checkpoint(TRUNCATE);")
        .map_err(|_| "database_checkpoint_failed")?;
    verify_integrity(&db)?;
    drop(db);
    let parent = target
        .parent()
        .ok_or_else(|| "storage_transition_existing_data_conflict".to_owned())?;
    let archive_dir = parent.join("conflicts");
    fs::create_dir_all(&archive_dir).map_err(|_| "backup_directory_unavailable")?;
    set_private_directory(&archive_dir)?;
    let name = target.file_name().unwrap_or_default().to_string_lossy();
    let archive = archive_dir.join(format!("{name}.{}.replaced", Uuid::new_v4()));
    fs::copy(target, &archive).map_err(|_| "database_recovery_copy_failed")?;
    set_private_file(&archive)?;
    verify_keyed_integrity(&archive, key)?;
    Ok(())
}

fn remove_database_sidecars(path: &Path) {
    for suffix in ["-wal", "-shm"] {
        let mut sidecar = path.as_os_str().to_os_string();
        sidecar.push(suffix);
        let _ = fs::remove_file(PathBuf::from(sidecar));
    }
}

fn decrypt_all_databases() -> Result<(), String> {
    let root = data_root()?;
    let mut staged = Vec::new();
    for database in [
        Database::Memory,
        Database::VideoProjects,
        Database::MediaLibrary,
    ] {
        let (plain, encrypted, recovery) = database_paths(&root, database)?;
        if !has_sqlite_artifacts(&encrypted) {
            continue;
        }
        let key = database_key(database, false)?;
        let source = open_keyed_database(&encrypted, &key)?;
        source
            .execute_batch("PRAGMA wal_checkpoint(TRUNCATE);")
            .map_err(|_| "database_checkpoint_failed")?;
        verify_integrity(&source)?;
        let fingerprint = database_fingerprint(&source)?;
        if let Some(parent) = plain.parent() {
            fs::create_dir_all(parent).map_err(|_| "database_directory_unavailable")?;
            set_private_directory(parent)?;
        }
        if let Some(parent) = recovery.parent() {
            fs::create_dir_all(parent).map_err(|_| "backup_directory_unavailable")?;
            set_private_directory(parent)?;
        }
        let plain_stage = stage_path(&plain);
        if plain_stage.exists() {
            verify_plaintext_export(&plain_stage, &fingerprint)?;
        } else {
            export_plaintext(&source, &plain_stage)?;
        }
        verify_plaintext_export(&plain_stage, &fingerprint)?;
        staged.push((plain_stage, plain, encrypted, recovery, key, fingerprint));
    }

    for (plain_stage, plain, encrypted, recovery, key, fingerprint) in staged {
        // The encrypted live file remains intact as the recovery copy after
        // the mode flips. Also retain a dated transition snapshot.
        preserve_encrypted_recovery(&encrypted, &recovery, &key)?;
        if plain.exists() {
            if verify_plaintext_fingerprint(&plain, &fingerprint).is_ok() {
                fs::remove_file(&plain_stage)
                    .map_err(|_| "database_migration_stage_cleanup_failed")?;
                continue;
            }
            return Err("storage_transition_existing_data_conflict".to_owned());
        }
        promote_stage(&plain_stage, &plain)?;
        verify_plaintext_export(&plain, &fingerprint)?;
    }
    Ok(())
}

fn verify_database_readable(db: &Connection, encrypted: bool) -> Result<(), String> {
    // Set the timeout before the first read: opening a WAL database may
    // briefly contend with another connection's recovery or checkpoint.
    db.busy_timeout(Duration::from_secs(10))
        .map_err(|_| "database_configuration_failed")?;
    for attempt in 0..3 {
        match db.query_row("SELECT count(*) FROM sqlite_master", [], |row| row.get::<_, i64>(0)) {
            Ok(_) => return Ok(()),
            Err(error) => {
                let code = match &error {
                    rusqlite::Error::SqliteFailure(details, _) => Some(details.code),
                    _ => None,
                };
                if matches!(code, Some(rusqlite::ErrorCode::DatabaseBusy | rusqlite::ErrorCode::DatabaseLocked))
                    && attempt < 2
                {
                    std::thread::sleep(Duration::from_millis(100 * (attempt + 1)));
                    continue;
                }
                let label = match code {
                    Some(rusqlite::ErrorCode::DatabaseBusy | rusqlite::ErrorCode::DatabaseLocked) => "database_busy",
                    Some(rusqlite::ErrorCode::DatabaseCorrupt) => "database_integrity_failed",
                    Some(rusqlite::ErrorCode::NotADatabase) if encrypted => "database_key_rejected_or_corrupt",
                    Some(rusqlite::ErrorCode::NotADatabase) => "database_format_unrecognized",
                    _ => "database_read_failed",
                };
                return Err(database_error(label, error).to_owned());
            }
        }
    }
    Err("database_read_failed".to_owned())
}

fn open_keyed_database(path: &Path, key: &str) -> Result<Connection, String> {
    let db = Connection::open(path).map_err(|_| "database_open_failed")?;
    db.execute_batch(&format!("PRAGMA key = \"x'{key}'\";"))
        .map_err(|_| "database_key_rejected")?;
    verify_database_readable(&db, true)?;
    db.execute_batch("PRAGMA cipher_memory_security = ON; PRAGMA foreign_keys = ON; PRAGMA secure_delete = ON; PRAGMA temp_store = MEMORY;")
        .map_err(|_| "database_configuration_failed")?;
    Ok(db)
}

fn export_plaintext(source: &Connection, target: &Path) -> Result<(), String> {
    if target.exists() {
        return Err("storage_transition_staging_conflict".to_owned());
    }
    fs::OpenOptions::new()
        .write(true)
        .create_new(true)
        .open(target)
        .map_err(|_| "database_export_stage_create_failed")?;
    set_private_file(target)?;
    source
        .execute(
            "ATTACH DATABASE ?1 AS storage_plain KEY ''",
            [target.to_string_lossy().as_ref()],
        )
        .map_err(|_| "database_export_attach_failed")?;
    let result = source
        .execute_batch("SELECT sqlcipher_export('storage_plain');")
        .map_err(|_| "database_export_failed".to_owned());
    let detach = source
        .execute_batch("DETACH DATABASE storage_plain")
        .map_err(|_| "database_export_detach_failed".to_owned());
    result?;
    detach?;
    set_private_file(target)
}

fn verify_plaintext_export(
    path: &Path,
    fingerprint: &[(String, i64, String)],
) -> Result<(), String> {
    let db = open_plaintext_source(path)?;
    verify_integrity(&db)?;
    if database_fingerprint(&db)? != fingerprint {
        return Err("database_migration_verification_failed".to_owned());
    }
    db.execute_batch("PRAGMA wal_checkpoint(TRUNCATE);")
        .map_err(|_| "database_checkpoint_failed")?;
    drop(db);
    set_private_file(path)
}

fn verify_plaintext_fingerprint(
    path: &Path,
    fingerprint: &[(String, i64, String)],
) -> Result<(), String> {
    verify_plaintext_export(path, fingerprint)
}

fn preserve_encrypted_recovery(source: &Path, recovery: &Path, key: &str) -> Result<(), String> {
    if recovery.exists() {
        return verify_keyed_integrity(recovery, key);
    }
    fs::copy(source, recovery).map_err(|_| "database_recovery_copy_failed")?;
    set_private_file(recovery)?;
    verify_keyed_integrity(recovery, key)
}

fn retire_plaintext_databases() -> Result<(), String> {
    let root = data_root()?;
    for database in [
        Database::Memory,
        Database::VideoProjects,
        Database::MediaLibrary,
    ] {
        let (plain, encrypted, _) = database_paths(&root, database)?;
        if !plain.exists() || !encrypted.exists() {
            continue;
        }
        let key = database_key(database, false)?;
        verify_keyed_integrity(&encrypted, &key)?;
        fs::remove_file(&plain).map_err(|_| "plaintext_retirement_failed")?;
        for suffix in ["-wal", "-shm"] {
            let mut sidecar = plain.as_os_str().to_os_string();
            sidecar.push(suffix);
            let _ = fs::remove_file(PathBuf::from(sidecar));
        }
    }
    Ok(())
}

pub(crate) fn media_operation(operation: &str, payload: &Value) -> Result<Value, String> {
    let mode_guard = STORAGE_MODE_LOCK.get_or_init(|| RwLock::new(()));
    let _mode_guard = mode_guard
        .read()
        .map_err(|_| "storage_transition_unavailable".to_owned())?;
    let protection = configured_protection()?.ok_or("storage_mode_choice_required")?;
    let data_root = data_root()?;
    if operation == "initialize" {
        for directory in ["media-library/files", "media-library/thumbnails"] {
            fs::create_dir_all(data_root.join(directory)).map_err(|_| "media_directory_unavailable")?;
        }
    }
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
            | "parallel_asset_get"
            | "parallel_asset_ref"
            | "parallel_asset_handle"
    ) {
        return Err("unsupported_storage_operation".to_owned());
    }
    if operation == "initialize"
        && protection == StorageProtection::Encrypted
        && has_sqlite_artifacts(&plaintext)
    {
        migrate_plaintext_database(&plaintext, &encrypted, &recovery, Database::MediaLibrary)?;
    }

    let db = open_encrypted(&encrypted, Database::MediaLibrary)?;
    db.execute_batch(
        "CREATE TABLE IF NOT EXISTS media (
            id TEXT PRIMARY KEY, kind TEXT NOT NULL, source TEXT NOT NULL,
            filename TEXT NOT NULL, mime_type TEXT NOT NULL, file_name TEXT NOT NULL,
            thumbnail_name TEXT NOT NULL DEFAULT '', width INTEGER, height INTEGER,
            aspect_ratio TEXT NOT NULL DEFAULT '16:9', created_at REAL NOT NULL,
            deleted_at REAL, content_hash TEXT NOT NULL DEFAULT ''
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
    let has_content_hash: bool = db
        .prepare("PRAGMA table_info(media)")
        .and_then(|mut statement| {
            statement
                .query_map([], |row| row.get::<_, String>(1))?
                .collect::<Result<Vec<_>, _>>()
        })
        .map_err(|_| "media_database_schema_failed".to_owned())?
        .iter()
        .any(|column| column == "content_hash");
    if !has_content_hash {
        db.execute(
            "ALTER TABLE media ADD COLUMN content_hash TEXT NOT NULL DEFAULT ''",
            [],
        )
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
            let content_hash = required_string(payload, "content_hash", 80)?;
            let created_at = payload
                .get("created_at")
                .and_then(Value::as_f64)
                .ok_or("invalid_request")?;
            if !matches!(kind, "image" | "video")
                || !matches!(source, "uploaded" | "generated")
                || !safe_media_filename(&filename)
                || !safe_media_filename(&file_name)
                || !content_hash.starts_with("sha256:")
                || content_hash.len() != 71
                || !content_hash[7..]
                    .bytes()
                    .all(|byte| byte.is_ascii_hexdigit())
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
                "INSERT INTO media (id,kind,source,filename,mime_type,file_name,thumbnail_name,width,height,aspect_ratio,created_at,deleted_at,content_hash) VALUES (?1,?2,?3,?4,?5,?6,?7,?8,?9,?10,?11,NULL,?12)",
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
                    created_at,
                    content_hash
                ],
            )
            .map_err(|_| "media_record_write_failed".to_owned())?;
            Ok(json!({"ok": true, "media": media_row(&db, &id)?.ok_or("media_not_found")?}))
        }
        "list" => {
            let kind = required_string(payload, "kind", 8)?;
            let sql = if kind == "bin" {
                "SELECT id,kind,source,filename,mime_type,file_name,thumbnail_name,width,height,aspect_ratio,created_at,deleted_at,content_hash FROM media WHERE deleted_at IS NOT NULL ORDER BY deleted_at DESC"
            } else if matches!(kind, "image" | "video") {
                "SELECT id,kind,source,filename,mime_type,file_name,thumbnail_name,width,height,aspect_ratio,created_at,deleted_at,content_hash FROM media WHERE kind=?1 AND deleted_at IS NULL ORDER BY rowid ASC"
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
        "get"
        | "parallel_asset_get"
        | "parallel_asset_ref"
        | "parallel_asset_handle"
        | "delete_permanently" => {
            let id = media_id(payload)?;
            let row = media_row(&db, &id)?;
            if operation == "get" {
                return Ok(json!({"ok":true,"media":row}));
            }
            if operation == "parallel_asset_ref" {
                let row = row.ok_or("media_not_found")?;
                let file_name = required_string(&row, "file_name", 260)?;
                let stored_hash = row
                    .get("content_hash")
                    .and_then(Value::as_str)
                    .filter(|hash| hash.starts_with("sha256:") && hash.len() == 71);
                let content_hash = if let Some(hash) = stored_hash {
                    hash.to_owned()
                } else {
                    let hash = hash_media_file(&data_root, file_name)?;
                    db.execute(
                        "UPDATE media SET content_hash=?1 WHERE id=?2 AND content_hash=''",
                        params![hash, id],
                    )
                    .map_err(|_| "media_record_write_failed")?;
                    hash
                };
                return Ok(json!({
                    "ok":true,
                    "asset_ref":{"asset_id":format!("media:{id}"),"content_hash":content_hash},
                    "media":row
                }));
            }
            if operation == "parallel_asset_get" {
                let row = row.ok_or("media_not_found")?;
                let file_name = required_string(&row, "file_name", 260)?;
                let expected_hash = required_string(payload, "content_hash", 80)?;
                let actual_hash = hash_media_file(&data_root, file_name)?;
                if actual_hash != expected_hash {
                    return Err("parallel_asset_integrity_check_failed".to_owned());
                }
                return Ok(json!({
                    "ok":true,
                    "asset_id":format!("media:{id}"),
                    "content_hash":actual_hash,
                    "media":row
                }));
            }
            if operation == "parallel_asset_handle" {
                let row = row.ok_or("media_not_found")?;
                let file_name = required_string(&row, "file_name", 260)?;
                let expected_hash = required_string(payload, "content_hash", 80)?;
                let media_root = data_root.join("media-library/files");
                let root = fs::canonicalize(&media_root).map_err(|_| "media_not_found")?;
                let path =
                    fs::canonicalize(media_root.join(file_name)).map_err(|_| "media_not_found")?;
                if !path.starts_with(&root)
                    || hash_media_file(
                        &data_root,
                        path.file_name()
                            .and_then(|name| name.to_str())
                            .ok_or("media_not_found")?,
                    )? != expected_hash
                {
                    return Err("parallel_asset_integrity_check_failed".to_owned());
                }
                return Ok(json!({
                    "ok":true,
                    "asset_id":format!("media:{id}"),
                    "content_hash":expected_hash,
                    "file_path":path.to_string_lossy(),
                    "media":row
                }));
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

fn parallel_now() -> f64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default()
        .as_secs_f64()
}

fn parallel_event(
    tx: &Transaction<'_>,
    run_id: &str,
    task_id: Option<&str>,
    event_type: &str,
    metadata: Value,
    now: f64,
) -> Result<i64, String> {
    let sequence: i64 = tx
        .query_row(
            "SELECT COALESCE(MAX(sequence),0)+1 FROM parallel_video_events WHERE run_id=?1",
            [run_id],
            |row| row.get(0),
        )
        .map_err(|_| "parallel_event_read_failed")?;
    let mut event = json!({"schema_version":1,"run_id":run_id,"sequence":sequence,
        "event_type":event_type,"timestamp_unix_seconds":now,"metadata":metadata});
    if let Some(task_id) = task_id {
        event["task_id"] = json!(task_id);
    }
    let serialized = serde_json::to_string(&event).map_err(|_| "invalid_request")?;
    tx.execute(
        "INSERT INTO parallel_video_events (run_id,sequence,event_type,event,created_at) VALUES (?1,?2,?3,?4,?5)",
        params![run_id, sequence, event_type, serialized, now],
    )
    .map_err(|error| database_error("parallel_event_write_failed", error))?;
    Ok(sequence)
}

fn parallel_token_matches(token: &str, stored_hash: &str) -> bool {
    let actual = format!("sha256:{:x}", Sha256::digest(token.as_bytes()));
    bool::from(actual.as_bytes().ct_eq(stored_hash.as_bytes()))
}

fn parallel_active_task(
    tx: &Transaction<'_>,
    run_id: &str,
    task_id: &str,
    lease_id: &str,
    token: &str,
) -> Result<Value, String> {
    let (run_status, task_status, envelope, token_hash, lease_status, expires_at): (
        String,
        String,
        String,
        String,
        String,
        f64,
    ) = tx
        .query_row(
            "SELECT r.status,t.status,t.envelope,l.token_hash,l.status,l.expires_at
         FROM parallel_video_runs r JOIN parallel_video_tasks t ON t.run_id=r.run_id
         JOIN parallel_video_task_leases l ON l.run_id=t.run_id AND l.task_id=t.task_id
         WHERE r.run_id=?1 AND t.task_id=?2 AND l.lease_id=?3",
            params![run_id, task_id, lease_id],
            |row| {
                Ok((
                    row.get(0)?,
                    row.get(1)?,
                    row.get(2)?,
                    row.get(3)?,
                    row.get(4)?,
                    row.get(5)?,
                ))
            },
        )
        .map_err(|_| "parallel_lease_access_denied")?;
    if run_status != "running"
        || task_status != "running"
        || lease_status != "active"
        || expires_at <= parallel_now()
        || !parallel_token_matches(token, &token_hash)
    {
        return Err("parallel_lease_access_denied".to_owned());
    }
    serde_json::from_str(&envelope).map_err(|_| "parallel_task_storage_invalid".to_owned())
}

pub(crate) fn video_operation(operation: &str, payload: &Value) -> Result<Value, String> {
    let mode_guard = STORAGE_MODE_LOCK.get_or_init(|| RwLock::new(()));
    let _mode_guard = mode_guard
        .read()
        .map_err(|_| "storage_transition_unavailable".to_owned())?;
    let protection = configured_protection()?.ok_or("storage_mode_choice_required")?;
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
            | "set_target_duration"
            | "update_manifest"
            | "job_put"
            | "job_get"
            | "job_recover"
            | "scene_qualification_put"
            | "scene_qualification_get"
            | "scene_profile_record"
            | "scene_benchmark_put"
            | "parallel_asset_put"
            | "parallel_asset_get"
            | "parallel_plan_create"
            | "parallel_plan_get"
            | "parallel_run_create"
            | "parallel_run_get"
            | "parallel_run_cancel"
            | "parallel_recoverable_runs"
            | "parallel_discardable_runs"
            | "parallel_run_recover"
            | "parallel_run_record_evaluation"
            | "parallel_run_gpu_latest"
            | "parallel_task_claim_attempt"
            | "parallel_lease_issue"
            | "parallel_lease_heartbeat"
            | "parallel_lease_cancel_ack"
            | "parallel_leases_reconcile"
            | "parallel_task_asset_authorize"
            | "parallel_task_lease_context"
            | "parallel_task_progress"
            | "parallel_artifact_record"
            | "parallel_task_accept_result"
    ) {
        return Err("unsupported_storage_operation".to_owned());
    }
    if operation == "initialize"
        && protection == StorageProtection::Encrypted
        && has_sqlite_artifacts(&plaintext)
    {
        migrate_plaintext_database(&plaintext, &encrypted, &recovery, Database::VideoProjects)?;
    }
    let mut db = open_encrypted(&encrypted, Database::VideoProjects)?;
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
    db.execute_batch(
        "CREATE TABLE IF NOT EXISTS local_video_jobs (
            id TEXT PRIMARY KEY, project_id TEXT NOT NULL, kind TEXT NOT NULL,
            status TEXT NOT NULL, updated_at REAL NOT NULL
        );",
    ).map_err(|_| "video_database_schema_failed")?;
    db.execute_batch(
        "CREATE TABLE IF NOT EXISTS parallel_video_runs (
            run_id TEXT PRIMARY KEY, plan_id TEXT NOT NULL, plan_version INTEGER NOT NULL,
            plan_hash TEXT NOT NULL, execution_mode TEXT NOT NULL,
            status TEXT NOT NULL, created_at REAL NOT NULL, updated_at REAL NOT NULL
        );
        CREATE TABLE IF NOT EXISTS parallel_video_tasks (
            run_id TEXT NOT NULL, task_id TEXT NOT NULL, idempotency_key TEXT NOT NULL UNIQUE,
            kind TEXT NOT NULL, status TEXT NOT NULL, envelope TEXT NOT NULL,
            result TEXT, created_at REAL NOT NULL, updated_at REAL NOT NULL,
            PRIMARY KEY(run_id, task_id),
            FOREIGN KEY(run_id) REFERENCES parallel_video_runs(run_id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS parallel_video_events (
            run_id TEXT NOT NULL, sequence INTEGER NOT NULL, event_type TEXT NOT NULL,
            event TEXT NOT NULL, created_at REAL NOT NULL,
            PRIMARY KEY(run_id, sequence),
            FOREIGN KEY(run_id) REFERENCES parallel_video_runs(run_id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS parallel_video_run_evaluations (
            run_id TEXT NOT NULL, sequence INTEGER NOT NULL,
            snapshot TEXT NOT NULL, policy TEXT NOT NULL, created_at REAL NOT NULL,
            PRIMARY KEY(run_id, sequence),
            FOREIGN KEY(run_id) REFERENCES parallel_video_runs(run_id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS parallel_video_assets (
            asset_id TEXT PRIMARY KEY, content_hash TEXT NOT NULL UNIQUE,
            media_type TEXT NOT NULL, content TEXT NOT NULL, created_at REAL NOT NULL
        );
        CREATE TABLE IF NOT EXISTS parallel_video_task_leases (
            lease_id TEXT PRIMARY KEY, run_id TEXT NOT NULL, task_id TEXT NOT NULL,
            owner_id TEXT NOT NULL, token_hash TEXT NOT NULL, status TEXT NOT NULL,
            issued_at REAL NOT NULL, heartbeat_at REAL NOT NULL, expires_at REAL NOT NULL,
            ended_at REAL,
            FOREIGN KEY(run_id,task_id) REFERENCES parallel_video_tasks(run_id,task_id)
        );
        CREATE UNIQUE INDEX IF NOT EXISTS parallel_video_active_task_lease
            ON parallel_video_task_leases(run_id,task_id)
            WHERE status IN ('active','cancel_requested');
        CREATE TABLE IF NOT EXISTS parallel_video_artifacts (
            asset_id TEXT PRIMARY KEY, run_id TEXT NOT NULL, task_id TEXT NOT NULL,
            content_hash TEXT NOT NULL, relative_path TEXT NOT NULL, created_at REAL NOT NULL,
            UNIQUE(run_id,task_id),
            FOREIGN KEY(run_id,task_id) REFERENCES parallel_video_tasks(run_id,task_id)
        );",
    )
    .map_err(|_| "video_database_schema_failed".to_owned())?;
    db.execute_batch(
        "CREATE TABLE IF NOT EXISTS parallel_video_plans (
            plan_id TEXT NOT NULL, plan_version INTEGER NOT NULL,
            content_hash TEXT NOT NULL, manifest TEXT NOT NULL,
            created_at REAL NOT NULL, PRIMARY KEY(plan_id, plan_version)
        );",
    )
    .map_err(|_| "video_database_schema_failed".to_owned())?;
    db.execute_batch(
        "CREATE TABLE IF NOT EXISTS scene_qualifications (
            project_id TEXT PRIMARY KEY REFERENCES video_projects(id) ON DELETE CASCADE,
            fingerprint TEXT NOT NULL, report TEXT NOT NULL, created_at REAL NOT NULL
        );",
    )
    .map_err(|_| "video_database_schema_failed".to_owned())?;
    db.execute_batch(
        "CREATE TABLE IF NOT EXISTS scene_machine_profile (
            singleton INTEGER PRIMARY KEY CHECK(singleton=1), fingerprint TEXT NOT NULL,
            hardware TEXT NOT NULL, updated_at REAL NOT NULL
        );
        CREATE TABLE IF NOT EXISTS scene_benchmarks (
            benchmark_key TEXT PRIMARY KEY, hardware_fingerprint TEXT NOT NULL,
            benchmark TEXT NOT NULL, created_at REAL NOT NULL
        );",
    )
    .map_err(|_| "video_database_schema_failed")?;
    match operation {
        "initialize" => Ok(json!({"ok":true,"fts_available":has_fts(&db)})),
        "job_recover" => {
            db.execute("UPDATE local_video_jobs SET status='failed' WHERE status IN ('queued','running','cancelling','finalizing')", [])
                .map_err(|_| "video_project_write_failed")?;
            Ok(json!({"ok":true}))
        }
        "job_put" => {
            let id = required_string(payload, "job_id", 32)?;
            let project = required_string(payload, "project_id", 64)?;
            let kind = required_string(payload, "kind", 32)?;
            let status = required_string(payload, "status", 32)?;
            if !matches!(status, "queued" | "running" | "cancelling" | "finalizing" | "complete" | "failed" | "cancelled") {
                return Err("invalid_request".into());
            }
            let now = payload["updated_at"].as_f64().ok_or("invalid_request")?;
            let tx = db.transaction_with_behavior(TransactionBehavior::Immediate).map_err(|_| "video_project_write_failed")?;
            tx.execute("INSERT INTO local_video_jobs VALUES (?1,?2,?3,?4,?5)
                ON CONFLICT(id) DO UPDATE SET status=excluded.status,updated_at=excluded.updated_at",
                params![id,project,kind,status,now]).map_err(|_| "video_project_write_failed")?;
            tx.execute("DELETE FROM local_video_jobs WHERE id IN (SELECT id FROM local_video_jobs
                WHERE status IN ('complete','failed','cancelled') ORDER BY updated_at DESC LIMIT -1 OFFSET 200)", [])
                .map_err(|_| "video_project_write_failed")?;
            tx.commit().map_err(|_| "video_project_write_failed")?;
            Ok(json!({"ok":true}))
        }
        "job_get" => {
            let id = required_string(payload, "job_id", 32)?;
            let job: Option<Value> = db.query_row(
                "SELECT id,project_id,kind,status FROM local_video_jobs WHERE id=?1", [id],
                |row| Ok(json!({"job_id":row.get::<_,String>(0)?,"project_id":row.get::<_,String>(1)?,
                    "kind":row.get::<_,String>(2)?,"status":row.get::<_,String>(3)?})))
                .optional().map_err(|_| "video_database_read_failed")?;
            Ok(json!({"ok":true,"job":job}))
        }
        "scene_profile_record" => {
            let fingerprint = required_string(payload, "hardware_fingerprint", 80)?;
            if !fingerprint.starts_with("sha256:") || fingerprint.len() != 71 {
                return Err("invalid_request".into());
            }
            let hardware = serde_json::to_string(
                payload
                    .get("hardware")
                    .filter(|v| v.is_object())
                    .ok_or("invalid_request")?,
            )
            .map_err(|_| "invalid_request")?;
            let now = payload["created_at"].as_f64().ok_or("invalid_request")?;
            let tx = db
                .transaction_with_behavior(TransactionBehavior::Immediate)
                .map_err(|_| "video_project_write_failed")?;
            let previous: Option<String> = tx
                .query_row(
                    "SELECT fingerprint FROM scene_machine_profile WHERE singleton=1",
                    [],
                    |row| row.get(0),
                )
                .optional()
                .map_err(|_| "video_database_read_failed")?;
            let changed = previous.as_deref().is_some_and(|old| old != fingerprint);
            let recorded = previous.is_none();
            if changed {
                tx.execute("DELETE FROM scene_benchmarks", [])
                    .map_err(|_| "video_project_write_failed")?;
            }
            tx.execute("INSERT INTO scene_machine_profile(singleton,fingerprint,hardware,updated_at) VALUES (1,?1,?2,?3)
                ON CONFLICT(singleton) DO UPDATE SET fingerprint=excluded.fingerprint,hardware=excluded.hardware,updated_at=excluded.updated_at",
                params![fingerprint,hardware,now]).map_err(|_| "video_project_write_failed")?;
            let benchmark: Option<String> = if let Some(key) = payload["benchmark_key"].as_str() {
                tx.query_row("SELECT benchmark FROM scene_benchmarks WHERE benchmark_key=?1 AND hardware_fingerprint=?2",
                    params![key,fingerprint], |row| row.get(0)).optional().map_err(|_| "video_database_read_failed")?
            } else {
                None
            };
            tx.commit().map_err(|_| "video_project_write_failed")?;
            Ok(
                json!({"ok":true,"hardware_changed":changed,"hardware_recorded":recorded,
                "benchmark":benchmark.and_then(|raw| serde_json::from_str::<Value>(&raw).ok())}),
            )
        }
        "scene_benchmark_put" => {
            let key = required_string(payload, "benchmark_key", 80)?;
            let fingerprint = required_string(payload, "hardware_fingerprint", 80)?;
            let benchmark = payload
                .get("benchmark")
                .filter(|v| v.is_object())
                .ok_or("invalid_request")?;
            let raw = serde_json::to_string(benchmark).map_err(|_| "invalid_request")?;
            if raw.len() > 4096 || !key.starts_with("sha256:") || key.len() != 71 {
                return Err("invalid_request".into());
            }
            let now = payload["created_at"].as_f64().ok_or("invalid_request")?;
            let current: Option<String> = db
                .query_row(
                    "SELECT fingerprint FROM scene_machine_profile WHERE singleton=1",
                    [],
                    |row| row.get(0),
                )
                .optional()
                .map_err(|_| "video_database_read_failed")?;
            if current.as_deref() != Some(fingerprint) {
                return Err("scene_hardware_changed".into());
            }
            db.execute("INSERT INTO scene_benchmarks(benchmark_key,hardware_fingerprint,benchmark,created_at) VALUES (?1,?2,?3,?4)
                ON CONFLICT(benchmark_key) DO UPDATE SET hardware_fingerprint=excluded.hardware_fingerprint,benchmark=excluded.benchmark,created_at=excluded.created_at",
                params![key,fingerprint,raw,now]).map_err(|_| "video_project_write_failed")?;
            Ok(json!({"ok":true}))
        }
        "scene_qualification_put" => {
            let id = video_id(payload)?;
            let fingerprint = required_string(payload, "fingerprint", 80)?;
            let report = serde_json::to_string(
                payload
                    .get("report")
                    .filter(|v| v.is_object())
                    .ok_or("invalid_request")?,
            )
            .map_err(|_| "invalid_request")?;
            if report.len() > 16384 {
                return Err("invalid_request".to_owned());
            }
            let now = payload["created_at"].as_f64().ok_or("invalid_request")?;
            video_row(&db, &id)?;
            db.execute("INSERT INTO scene_qualifications(project_id,fingerprint,report,created_at) VALUES (?1,?2,?3,?4)
                ON CONFLICT(project_id) DO UPDATE SET fingerprint=excluded.fingerprint,report=excluded.report,created_at=excluded.created_at",
                params![id,fingerprint,report,now]).map_err(|_| "video_project_write_failed")?;
            Ok(json!({"ok":true}))
        }
        "scene_qualification_get" => {
            let id = video_id(payload)?;
            let row = db.query_row("SELECT fingerprint,report,created_at FROM scene_qualifications WHERE project_id=?1",
                [&id], |row| Ok((row.get::<_,String>(0)?,row.get::<_,String>(1)?,row.get::<_,f64>(2)?))).optional()
                .map_err(|_| "video_database_read_failed")?;
            let result = match row {
                Some((fingerprint, report, created_at)) => json!({"fingerprint":fingerprint,
                    "report":serde_json::from_str::<Value>(&report).map_err(|_| "invalid_request")?,"created_at":created_at}),
                None => Value::Null,
            };
            Ok(json!({"ok":true,"qualification":result}))
        }
        "parallel_asset_put" => {
            let asset_id = required_string(payload, "asset_id", 80)?;
            let content_hash = required_string(payload, "content_hash", 80)?;
            let content = payload.get("content").ok_or("parallel_asset_invalid")?;
            let media_type = required_string(payload, "media_type", 64)?;
            let created_at = payload
                .get("created_at")
                .and_then(Value::as_f64)
                .ok_or("invalid_request")?;
            let content_json =
                serde_json::to_string(content).map_err(|_| "parallel_asset_invalid")?;
            if content_json.len() > 2 * 1024 * 1024 {
                return Err("parallel_asset_too_large".to_owned());
            }
            let actual_hash = format!("sha256:{:x}", Sha256::digest(content_json.as_bytes()));
            if !asset_id.starts_with("sha256:")
                || asset_id != content_hash
                || actual_hash != content_hash
                || media_type != "application/json"
            {
                return Err("parallel_asset_hash_mismatch".to_owned());
            }
            let inserted = db.execute(
                "INSERT OR IGNORE INTO parallel_video_assets (asset_id,content_hash,media_type,content,created_at) VALUES (?1,?2,?3,?4,?5)",
                params![asset_id, content_hash, media_type, content_json, created_at],
            )
            .map_err(|_| "parallel_asset_write_failed")?;
            let stored: String = db
                .query_row(
                    "SELECT content FROM parallel_video_assets WHERE asset_id=?1 AND content_hash=?2",
                    params![asset_id, content_hash],
                    |row| row.get(0),
                )
                .map_err(|_| "parallel_asset_write_failed")?;
            if stored != content_json {
                return Err("parallel_asset_hash_conflict".to_owned());
            }
            Ok(
                json!({"ok":true,"asset_id":asset_id,"content_hash":content_hash,"deduplicated":inserted == 0}),
            )
        }
        "parallel_asset_get" => {
            let asset_id = required_string(payload, "asset_id", 80)?;
            let content_hash = required_string(payload, "content_hash", 80)?;
            let (media_type, raw) = db
                .query_row(
                    "SELECT media_type,content FROM parallel_video_assets WHERE asset_id=?1 AND content_hash=?2",
                    params![asset_id, content_hash],
                    |row| Ok((row.get::<_, String>(0)?, row.get::<_, String>(1)?)),
                )
                .map_err(|_| "parallel_asset_not_found")?;
            if raw.len() > 2 * 1024 * 1024
                || format!("sha256:{:x}", Sha256::digest(raw.as_bytes())) != content_hash
            {
                return Err("parallel_asset_integrity_check_failed".to_owned());
            }
            let content: Value =
                serde_json::from_str(&raw).map_err(|_| "parallel_asset_storage_invalid")?;
            Ok(
                json!({"ok":true,"asset_id":asset_id,"content_hash":content_hash,"media_type":media_type,"content":content}),
            )
        }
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
            let revision = payload.get("create_revision").and_then(Value::as_bool) == Some(true);
            let changed = db.execute("UPDATE video_projects SET title=?1,mode=?2,prompt=?3,target_duration=?4,aspect_ratio=?5,frame_rate=?6,output_path=?7,manifest=?8,updated_at=?9,status='draft' WHERE id=?10 AND (status='draft' OR (status='generated' AND ?11))", params![values.1,values.2,values.3,values.4,values.5,values.6,values.7,values.8,values.10,values.0,revision])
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
            let offset = payload.get("offset").and_then(Value::as_u64).unwrap_or(0) as usize;
            let paged = payload.get("offset").is_some();
            let total = ids.len();
            let mut size = 0usize;
            for id in ids.into_iter().skip(offset) {
                if let Some(project) = video_row(&db, &id)? {
                    let project_size = serde_json::to_vec(&project).map_err(|_| "video_database_read_failed")?.len();
                    if paged && !projects.is_empty() && size + project_size > 400_000 {
                        break;
                    }
                    size += project_size;
                    projects.push(project);
                }
            }
            let next = offset + projects.len();
            Ok(json!({"ok":true,"projects":projects,"next_offset":if paged && next < total { Some(next) } else { None }}))
        }
        "set_status" => {
            let id = video_id(payload)?;
            let status = required_string(payload, "status", 16)?;
            if !matches!(status, "draft" | "generated" | "generating") {
                return Err("invalid_request".to_owned());
            }
            let changed = db.execute("UPDATE video_projects SET status=?1,updated_at=?2 WHERE id=?3 AND ((status IN ('draft','generated') AND ?1='generating') OR (status='generating' AND ?1 IN ('draft','generated')))",params![status,payload.get("updated_at").and_then(Value::as_f64).ok_or("invalid_request")?,id]).map_err(|_|"video_project_write_failed")?;
            if changed != 1 {
                return Err("video_project_state_conflict".to_owned());
            }
            Ok(json!({"ok":true,"project":video_row(&db,&id)?}))
        }
        "set_target_duration" => {
            // Measured character-speech duration, persisted mid-generation
            // so export conforms to the speech instead of re-padding the
            // trimmed clip to the planned estimate.
            let id = video_id(payload)?;
            let seconds = payload
                .get("target_duration")
                .and_then(Value::as_f64)
                .filter(|value| value.is_finite() && *value > 0.0)
                .ok_or("invalid_request")?;
            let changed = db.execute("UPDATE video_projects SET target_duration=?1,updated_at=?2 WHERE id=?3 AND status='generating'",params![seconds,payload.get("updated_at").and_then(Value::as_f64).ok_or("invalid_request")?,id]).map_err(|_|"video_project_write_failed")?;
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
        "parallel_plan_create" => {
            let plan = payload
                .get("plan")
                .filter(|value| value.is_object())
                .ok_or("invalid_request")?;
            let plan_id = required_string(plan, "plan_id", 64)?;
            let plan_version = plan
                .get("plan_version")
                .and_then(Value::as_u64)
                .filter(|version| *version == 1)
                .ok_or("invalid_request")?;
            let content_hash = required_string(plan, "content_hash", 80)?;
            let manifest = serde_json::to_string(plan).map_err(|_| "invalid_request")?;
            let created_at = payload
                .get("created_at")
                .and_then(Value::as_f64)
                .ok_or("invalid_request")?;
            db.execute(
                "INSERT INTO parallel_video_plans (plan_id,plan_version,content_hash,manifest,created_at) VALUES (?1,?2,?3,?4,?5)",
                params![plan_id, plan_version, content_hash, manifest, created_at],
            )
            .map_err(|_| "parallel_plan_write_failed".to_owned())?;
            Ok(json!({"ok":true}))
        }
        "parallel_plan_get" => {
            let plan_id = required_string(payload, "plan_id", 64)?;
            let plan_version = payload
                .get("plan_version")
                .and_then(Value::as_u64)
                .filter(|version| *version == 1)
                .ok_or("parallel_plan_not_found")?;
            let manifest = db
                .query_row(
                    "SELECT manifest FROM parallel_video_plans WHERE plan_id=?1 AND plan_version=?2",
                    params![plan_id, plan_version],
                    |row| row.get::<_, String>(0),
                )
                .map_err(|_| "parallel_plan_not_found")?;
            let plan: Value =
                serde_json::from_str(&manifest).map_err(|_| "parallel_plan_storage_invalid")?;
            Ok(json!({"ok":true,"plan":plan}))
        }
        "parallel_run_create" => {
            let run = payload
                .get("run")
                .filter(|value| value.is_object())
                .ok_or("invalid_request")?;
            let run_id = required_string(run, "run_id", 64)?;
            let plan_ref = run
                .get("plan_ref")
                .filter(|value| value.is_object())
                .ok_or("invalid_request")?;
            let plan_id = required_string(plan_ref, "plan_id", 64)?;
            let plan_version = plan_ref
                .get("plan_version")
                .and_then(Value::as_u64)
                .ok_or("invalid_request")?;
            let plan_hash = required_string(plan_ref, "content_hash", 80)?;
            let execution_mode = required_string(run, "execution_mode", 24)?;
            let status = required_string(run, "status", 24)?;
            if execution_mode != "parallel"
                || status != "prepared"
                || run.get("schema_version").and_then(Value::as_u64) != Some(1)
            {
                return Err("invalid_request".to_owned());
            }
            let created_at = run
                .get("created_at_unix_seconds")
                .and_then(Value::as_u64)
                .ok_or("invalid_request")? as f64;
            let tasks = payload
                .get("tasks")
                .and_then(Value::as_array)
                .ok_or("invalid_request")?;
            let events = payload
                .get("events")
                .and_then(Value::as_array)
                .ok_or("invalid_request")?;
            let tx = db
                .transaction_with_behavior(TransactionBehavior::Immediate)
                .map_err(|_| "parallel_run_write_failed")?;
            tx.execute(
                "INSERT INTO parallel_video_runs (run_id,plan_id,plan_version,plan_hash,execution_mode,status,created_at,updated_at) VALUES (?1,?2,?3,?4,?5,?6,?7,?7)",
                params![run_id, plan_id, plan_version, plan_hash, execution_mode, status, created_at],
            ).map_err(|_| "parallel_run_write_failed")?;
            for task in tasks {
                if task.get("run_id").and_then(Value::as_str) != Some(run_id)
                    || task.get("status").and_then(Value::as_str) != Some("planned")
                    || task.get("schema_version").and_then(Value::as_u64) != Some(1)
                {
                    return Err("parallel_task_invalid".to_owned());
                }
                let task_id = required_string(task, "task_id", 64)?;
                let idempotency_key = required_string(task, "idempotency_key", 256)?;
                let kind = required_string(task, "kind", 32)?;
                let envelope = serde_json::to_string(task).map_err(|_| "invalid_request")?;
                tx.execute(
                    "INSERT INTO parallel_video_tasks (run_id,task_id,idempotency_key,kind,status,envelope,result,created_at,updated_at) VALUES (?1,?2,?3,?4,'planned',?5,NULL,?6,?6)",
                    params![run_id, task_id, idempotency_key, kind, envelope, created_at],
                ).map_err(|_| "parallel_task_write_failed")?;
            }
            let mut expected_sequence = 1_u64;
            for event in events {
                if event.get("run_id").and_then(Value::as_str) != Some(run_id)
                    || event.get("schema_version").and_then(Value::as_u64) != Some(1)
                    || event.get("sequence").and_then(Value::as_u64) != Some(expected_sequence)
                {
                    return Err("parallel_event_invalid".to_owned());
                }
                let sequence = expected_sequence as i64;
                let event_type = required_string(event, "event_type", 64)?;
                let event_json = serde_json::to_string(event).map_err(|_| "invalid_request")?;
                tx.execute(
                    "INSERT INTO parallel_video_events (run_id,sequence,event_type,event,created_at) VALUES (?1,?2,?3,?4,?5)",
                    params![run_id, sequence, event_type, event_json, created_at],
                ).map_err(|error| database_error("parallel_event_write_failed", error))?;
                expected_sequence += 1;
            }
            tx.commit().map_err(|_| "parallel_run_write_failed")?;
            Ok(json!({"ok":true}))
        }
        "parallel_run_get" => {
            let run_id = required_string(payload, "run_id", 64)?;
            let after = payload
                .get("after_sequence")
                .and_then(Value::as_u64)
                .unwrap_or(0)
                .min(i64::MAX as u64) as i64;
            let mut run = db.query_row(
                "SELECT run_id,plan_id,plan_version,plan_hash,execution_mode,status,created_at,updated_at FROM parallel_video_runs WHERE run_id=?1",
                [&run_id], |row| Ok(json!({
                    "run_id":row.get::<_,String>(0)?, "plan_id":row.get::<_,String>(1)?,
                    "plan_version":row.get::<_,u64>(2)?, "plan_hash":row.get::<_,String>(3)?,
                    "execution_mode":row.get::<_,String>(4)?, "status":row.get::<_,String>(5)?,
                    "created_at_unix_seconds":row.get::<_,f64>(6)?, "updated_at_unix_seconds":row.get::<_,f64>(7)?
                })),
            ).map_err(|_| "parallel_run_not_found")?;
            let latest_sequence: u64 = db
                .query_row(
                    "SELECT COALESCE(MAX(sequence),0) FROM parallel_video_events WHERE run_id=?1",
                    [&run_id],
                    |row| row.get(0),
                )
                .map_err(|_| "parallel_event_read_failed")?;
            run["latest_event_sequence"] = json!(latest_sequence);
            let mut task_statement = db.prepare("SELECT envelope,status,result FROM parallel_video_tasks WHERE run_id=?1 ORDER BY created_at,task_id").map_err(|_| "parallel_run_read_failed")?;
            let task_rows = task_statement
                .query_map([&run_id], |row| {
                    Ok((
                        row.get::<_, String>(0)?,
                        row.get::<_, String>(1)?,
                        row.get::<_, Option<String>>(2)?,
                    ))
                })
                .map_err(|_| "parallel_run_read_failed")?;
            let mut tasks = Vec::new();
            for row in task_rows {
                let (envelope, status, result) = row.map_err(|_| "parallel_run_read_failed")?;
                let mut task = serde_json::from_str::<Value>(&envelope)
                    .map_err(|_| "parallel_run_storage_invalid")?;
                task["status"] = json!(status);
                task["result"] = match result {
                    Some(raw) => {
                        serde_json::from_str(&raw).map_err(|_| "parallel_run_storage_invalid")?
                    }
                    None => Value::Null,
                };
                tasks.push(task);
            }
            let mut event_statement = db.prepare("SELECT event FROM parallel_video_events WHERE run_id=?1 AND sequence>?2 ORDER BY sequence").map_err(|_| "parallel_run_read_failed")?;
            let event_rows = event_statement
                .query_map(params![run_id, after], |row| row.get::<_, String>(0))
                .map_err(|_| "parallel_run_read_failed")?;
            let mut events = Vec::new();
            for row in event_rows {
                events.push(
                    serde_json::from_str::<Value>(&row.map_err(|_| "parallel_run_read_failed")?)
                        .map_err(|_| "parallel_run_storage_invalid")?,
                );
            }
            let latest_evaluation = db.query_row(
                "SELECT snapshot,policy FROM parallel_video_run_evaluations WHERE run_id=?1 ORDER BY sequence DESC LIMIT 1",
                [&run_id],
                |row| Ok((row.get::<_,String>(0)?,row.get::<_,String>(1)?)),
            ).optional().map_err(|_| "parallel_run_read_failed")?;
            if let Some((snapshot, policy)) = latest_evaluation {
                run["latest_resource_snapshot"] =
                    serde_json::from_str(&snapshot).map_err(|_| "parallel_run_storage_invalid")?;
                run["latest_scheduler_policy"] =
                    serde_json::from_str(&policy).map_err(|_| "parallel_run_storage_invalid")?;
            } else {
                run["latest_resource_snapshot"] = Value::Null;
                run["latest_scheduler_policy"] = Value::Null;
            }
            Ok(json!({"ok":true,"run":run,"tasks":tasks,"events":events}))
        }
        "parallel_run_gpu_latest" => {
            let run_id = required_string(payload, "run_id", 64)?;
            let raw = db.query_row(
                "SELECT e.event FROM parallel_video_events e JOIN parallel_video_tasks t
                 ON t.run_id=e.run_id AND t.task_id=json_extract(e.event,'$.task_id')
                 WHERE e.run_id=?1 AND e.event_type='task_gpu_sample' AND t.status='running'
                 ORDER BY e.sequence DESC LIMIT 1", [run_id], |row| row.get::<_, String>(0)
            ).optional().map_err(|_| "parallel_event_read_failed")?;
            let event = raw.map(|value| serde_json::from_str::<Value>(&value)).transpose()
                .map_err(|_| "parallel_run_storage_invalid")?;
            Ok(json!({"event":event}))
        }
        "parallel_discardable_runs" => {
            let project_id = required_string(payload, "project_id", 128)?;
            let mut statement = db.prepare(
                "SELECT r.run_id,r.status,p.manifest FROM parallel_video_runs r
                 JOIN parallel_video_plans p ON p.plan_id=r.plan_id AND p.plan_version=r.plan_version"
            ).map_err(|_| "parallel_run_read_failed")?;
            let rows = statement.query_map([], |row| Ok((row.get::<_, String>(0)?,
                row.get::<_, String>(1)?, row.get::<_, String>(2)?)))
                .map_err(|_| "parallel_run_read_failed")?;
            let mut runs = Vec::new();
            for row in rows {
                let (id, status, raw) = row.map_err(|_| "parallel_run_read_failed")?;
                let plan: Value = serde_json::from_str(&raw).map_err(|_| "parallel_plan_storage_invalid")?;
                if plan["project_id"].as_str() != Some(project_id) { continue; }
                if !matches!(status.as_str(), "failed" | "cancelled" | "complete") {
                    return Err("parallel_run_still_active_or_needs_recovery".into());
                }
                let active: i64 = db.query_row(
                    "SELECT COUNT(*) FROM parallel_video_task_leases WHERE run_id=?1
                     AND status IN ('active','cancel_requested','orphaned','orphaned_cancel')",
                    [&id], |row| row.get(0)).map_err(|_| "parallel_lease_read_failed")?;
                if active != 0 { return Err("parallel_run_still_active_or_needs_recovery".into()); }
                runs.push(id);
            }
            Ok(json!({"runs":runs}))
        }
        "parallel_recoverable_runs" => {
            let project_id = required_string(payload, "project_id", 128)?;
            let mut statement = db.prepare(
                "SELECT r.run_id,p.manifest FROM parallel_video_runs r JOIN parallel_video_plans p
                 ON p.plan_id=r.plan_id AND p.plan_version=r.plan_version
                 WHERE r.status='recovery_required' ORDER BY r.updated_at DESC"
            ).map_err(|_| "parallel_run_read_failed")?;
            let rows = statement.query_map([], |row| Ok((row.get::<_, String>(0)?, row.get::<_, String>(1)?)))
                .map_err(|_| "parallel_run_read_failed")?;
            let mut runs = Vec::new();
            for row in rows {
                let (run_id, raw) = row.map_err(|_| "parallel_run_read_failed")?;
                let plan: Value = serde_json::from_str(&raw).map_err(|_| "parallel_plan_storage_invalid")?;
                if plan["project_id"].as_str() != Some(project_id) { continue; }
                let mut leases = db.prepare(
                    "SELECT owner_id,status FROM parallel_video_task_leases WHERE run_id=?1
                     AND status IN ('active','cancel_requested','orphaned','orphaned_cancel')"
                ).map_err(|_| "parallel_lease_read_failed")?;
                let owners = leases.query_map([&run_id], |row| Ok(json!({"owner_id":row.get::<_, String>(0)?,"status":row.get::<_, String>(1)?})))
                    .map_err(|_| "parallel_lease_read_failed")?
                    .collect::<Result<Vec<_>, _>>().map_err(|_| "parallel_lease_read_failed")?;
                runs.push(json!({"run_id":run_id,"owners":owners}));
            }
            Ok(json!({"runs":runs}))
        }
        "parallel_run_recover" => {
            let run_id = required_string(payload, "run_id", 64)?;
            let confirmed = payload["stopped_owners"].as_array().ok_or("parallel_recovery_confirmation_required")?;
            let now = parallel_now();
            let tx = db.transaction_with_behavior(TransactionBehavior::Immediate)
                .map_err(|_| "parallel_run_write_failed")?;
            let status: String = tx.query_row("SELECT status FROM parallel_video_runs WHERE run_id=?1",
                [run_id], |row| row.get(0)).map_err(|_| "parallel_run_not_found")?;
            if status != "recovery_required" { return Err("parallel_run_not_recoverable".into()); }
            let leases = {
                let mut stmt = tx.prepare("SELECT lease_id,owner_id,status FROM parallel_video_task_leases
                    WHERE run_id=?1 AND status IN ('active','cancel_requested','orphaned','orphaned_cancel')")
                    .map_err(|_| "parallel_lease_read_failed")?;
                let rows = stmt.query_map([run_id], |row| Ok((row.get::<_, String>(0)?, row.get::<_, String>(1)?, row.get::<_, String>(2)?)))
                    .map_err(|_| "parallel_lease_read_failed")?;
                rows.collect::<Result<Vec<_>, _>>().map_err(|_| "parallel_lease_read_failed")?
            };
            for (_, owner, status) in &leases {
                if status != "orphaned" || !confirmed.iter().any(|v| v.as_str() == Some(owner.as_str())) {
                    return Err("parallel_recovery_confirmation_required".into());
                }
            }
            // An export may already have registered an external side effect. Never replay it.
            let export_started: i64 = tx.query_row(
                "SELECT COUNT(*) FROM parallel_video_task_leases l JOIN parallel_video_tasks t
                 ON t.run_id=l.run_id AND t.task_id=l.task_id
                 WHERE l.run_id=?1 AND t.kind='finalize_export'", [run_id], |row| row.get(0)
            ).map_err(|_| "parallel_lease_read_failed")?;
            if export_started != 0 { return Err("parallel_export_reconciliation_required".into()); }
            let tasks = {
                let mut stmt = tx.prepare("SELECT kind,status,envelope FROM parallel_video_tasks WHERE run_id=?1 ORDER BY rowid DESC")
                    .map_err(|_| "parallel_task_read_failed")?;
                let rows = stmt.query_map([run_id], |row| Ok((row.get::<_, String>(0)?, row.get::<_, String>(1)?, row.get::<_, String>(2)?)))
                    .map_err(|_| "parallel_task_read_failed")?;
                rows.collect::<Result<Vec<_>, _>>().map_err(|_| "parallel_task_read_failed")?
            };
            let mut prior: Option<String> = None;
            let mut rebuilding = false;
            for kind in ["generate_full_clip", "review_full_clip", "finalize_export"] {
                let (_, task_status, raw) = tasks.iter().find(|(k, _, _)| k == kind)
                    .ok_or("parallel_task_storage_invalid")?;
                let mut task: Value = serde_json::from_str(raw).map_err(|_| "parallel_task_storage_invalid")?;
                if task_status == "succeeded" && !rebuilding {
                    if kind == "finalize_export" { return Err("parallel_export_reconciliation_required".into()); }
                    prior = Some(task["task_id"].as_str().ok_or("parallel_task_storage_invalid")?.to_owned());
                    continue;
                }
                if !matches!(task_status.as_str(), "interrupted" | "cancelled" | "planned") {
                    return Err("parallel_task_not_recoverable".into());
                }
                rebuilding = true;
                let task_id = uuid::Uuid::new_v4().simple().to_string();
                let attempt = task["target"]["attempt"].as_u64().ok_or("parallel_task_storage_invalid")? + 1;
                task["task_id"] = json!(task_id);
                task["idempotency_key"] = json!(format!("{run_id}/{task_id}/{attempt}/{kind}"));
                task["target"]["attempt"] = json!(attempt);
                task["depends_on_task_ids"] = json!(prior.iter().cloned().collect::<Vec<_>>());
                task["status"] = json!("planned");
                task["result"] = Value::Null;
                task["created_at_unix_seconds"] = json!(now);
                tx.execute("INSERT INTO parallel_video_tasks (run_id,task_id,idempotency_key,kind,status,envelope,result,created_at,updated_at)
                    VALUES (?1,?2,?3,?4,'planned',?5,NULL,?6,?6)",
                    params![run_id,task_id,task["idempotency_key"].as_str().ok_or("parallel_task_storage_invalid")?,kind,
                        serde_json::to_string(&task).map_err(|_| "parallel_task_storage_invalid")?,now])
                    .map_err(|_| "parallel_task_write_failed")?;
                parallel_event(&tx, run_id, Some(&task_id), "task_planned", json!({"kind":kind,"attempt":attempt}), now)?;
                prior = Some(task_id);
            }
            for (lease_id, _, _) in leases {
                tx.execute("UPDATE parallel_video_task_leases SET status='stopped',ended_at=?1 WHERE lease_id=?2 AND status='orphaned'",
                    params![now,lease_id]).map_err(|_| "parallel_lease_write_failed")?;
            }
            tx.execute("UPDATE parallel_video_runs SET status='prepared',updated_at=?1 WHERE run_id=?2", params![now,run_id])
                .map_err(|_| "parallel_run_write_failed")?;
            parallel_event(&tx, run_id, None, "run_recovered", json!({"status":"prepared","operator_confirmed_stopped":true}), now)?;
            tx.commit().map_err(|_| "parallel_run_write_failed")?;
            Ok(json!({"ok":true,"status":"prepared"}))
        }
        "parallel_run_cancel" => {
            let run_id = required_string(payload, "run_id", 64)?;
            let tx = db
                .transaction_with_behavior(TransactionBehavior::Immediate)
                .map_err(|_| "parallel_run_write_failed")?;
            let status = tx
                .query_row(
                    "SELECT status FROM parallel_video_runs WHERE run_id=?1",
                    [&run_id],
                    |row| row.get::<_, String>(0),
                )
                .map_err(|_| "parallel_run_not_found")?;
            if status == "cancelled" {
                tx.commit().map_err(|_| "parallel_run_write_failed")?;
                return Ok(json!({"ok":true,"status":"cancelled","already_terminal":true}));
            }
            if status == "cancelling" {
                tx.commit().map_err(|_| "parallel_run_write_failed")?;
                return Ok(json!({"ok":true,"status":"cancelling","already_terminal":false}));
            }
            if status == "running" {
                let now = parallel_now();
                tx.execute(
                    "UPDATE parallel_video_runs SET status='cancelling',updated_at=?1 WHERE run_id=?2",
                    params![now, run_id],
                ).map_err(|_| "parallel_run_write_failed")?;
                parallel_event(
                    &tx,
                    run_id,
                    None,
                    "run_cancel_requested",
                    json!({"status":"cancelling"}),
                    now,
                )?;
                let tasks = {
                    let mut stmt = tx.prepare(
                        "SELECT task_id,status FROM parallel_video_tasks WHERE run_id=?1 AND status IN ('planned','running') ORDER BY task_id"
                    ).map_err(|_| "parallel_task_read_failed")?;
                    let rows = stmt
                        .query_map([run_id], |row| {
                            Ok((row.get::<_, String>(0)?, row.get::<_, String>(1)?))
                        })
                        .map_err(|_| "parallel_task_read_failed")?;
                    rows.collect::<Result<Vec<_>, _>>()
                        .map_err(|_| "parallel_task_read_failed")?
                };
                for (task_id, task_status) in tasks {
                    if task_status == "planned" {
                        tx.execute(
                            "UPDATE parallel_video_tasks SET status='cancelled',updated_at=?1 WHERE run_id=?2 AND task_id=?3",
                            params![now, run_id, task_id],
                        ).map_err(|_| "parallel_task_write_failed")?;
                        parallel_event(
                            &tx,
                            run_id,
                            Some(&task_id),
                            "task_cancelled",
                            json!({"reason":"run_cancelled"}),
                            now,
                        )?;
                    } else {
                        let changed = tx.execute(
                            "UPDATE parallel_video_task_leases SET status='cancel_requested',expires_at=MIN(expires_at,?1) WHERE run_id=?2 AND task_id=?3 AND status='active'",
                            params![now + 10.0, run_id, task_id],
                        ).map_err(|_| "parallel_lease_write_failed")?;
                        if changed != 1 {
                            return Err("parallel_active_lease_missing".to_owned());
                        }
                        tx.execute(
                            "UPDATE parallel_video_tasks SET status='cancel_requested',updated_at=?1 WHERE run_id=?2 AND task_id=?3",
                            params![now, run_id, task_id],
                        ).map_err(|_| "parallel_task_write_failed")?;
                        parallel_event(
                            &tx,
                            run_id,
                            Some(&task_id),
                            "task_cancel_requested",
                            json!({"status":"cancel_requested"}),
                            now,
                        )?;
                    }
                }
                let pending: i64 = tx.query_row(
                    "SELECT COUNT(*) FROM parallel_video_tasks WHERE run_id=?1 AND status IN ('running','cancel_requested')",
                    [run_id], |row| row.get(0),
                ).map_err(|_| "parallel_task_read_failed")?;
                if pending == 0 {
                    tx.execute("UPDATE parallel_video_runs SET status='cancelled',updated_at=?1 WHERE run_id=?2",
                        params![now, run_id]).map_err(|_| "parallel_run_write_failed")?;
                    parallel_event(
                        &tx,
                        run_id,
                        None,
                        "run_terminal",
                        json!({"status":"cancelled"}),
                        now,
                    )?;
                }
                tx.commit().map_err(|_| "parallel_run_write_failed")?;
                return Ok(
                    json!({"ok":true,"status":if pending == 0 {"cancelled"} else {"cancelling"},"already_terminal":false}),
                );
            }
            if status != "prepared" {
                return Err("parallel_run_cancel_state_conflict".to_owned());
            }
            let planned_task_ids = {
                let mut statement = tx.prepare("SELECT task_id FROM parallel_video_tasks WHERE run_id=?1 AND status='planned' ORDER BY task_id").map_err(|_| "parallel_task_read_failed")?;
                let rows = statement
                    .query_map([&run_id], |row| row.get::<_, String>(0))
                    .map_err(|_| "parallel_task_read_failed")?;
                rows.collect::<Result<Vec<_>, _>>()
                    .map_err(|_| "parallel_task_read_failed")?
            };
            let now = std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .unwrap_or_default()
                .as_secs() as f64;
            tx.execute(
                "UPDATE parallel_video_runs SET status='cancelled',updated_at=?1 WHERE run_id=?2",
                params![now, run_id],
            )
            .map_err(|_| "parallel_run_write_failed")?;
            tx.execute("UPDATE parallel_video_tasks SET status='cancelled',updated_at=?1 WHERE run_id=?2 AND status='planned'", params![now,run_id]).map_err(|_| "parallel_task_write_failed")?;
            let last: i64 = tx
                .query_row(
                    "SELECT COALESCE(MAX(sequence),0) FROM parallel_video_events WHERE run_id=?1",
                    [&run_id],
                    |row| row.get(0),
                )
                .map_err(|_| "parallel_event_read_failed")?;
            let mut sequence = last + 1;
            let mut append_event = |event_type: &str, metadata: Value| -> Result<(), String> {
                let event = json!({"schema_version":1,"run_id":run_id,"sequence":sequence,"event_type":event_type,"timestamp_unix_seconds":now,"metadata":metadata});
                let serialized = serde_json::to_string(&event).map_err(|_| "invalid_request")?;
                tx.execute("INSERT INTO parallel_video_events (run_id,sequence,event_type,event,created_at) VALUES (?1,?2,?3,?4,?5)", params![run_id,sequence,event_type,serialized,now]).map_err(|error| database_error("parallel_event_write_failed", error))?;
                sequence += 1;
                Ok(())
            };
            append_event("run_cancel_requested", json!({"status":"cancelling"}))?;
            for task_id in planned_task_ids {
                append_event(
                    "task_cancelled",
                    json!({"task_id":task_id,"status":"cancelled"}),
                )?;
            }
            append_event("run_terminal", json!({"status":"cancelled"}))?;
            drop(append_event);
            tx.commit().map_err(|_| "parallel_run_write_failed")?;
            Ok(json!({"ok":true,"status":"cancelled","already_terminal":false}))
        }
        "parallel_run_record_evaluation" => {
            let run_id = required_string(payload, "run_id", 64)?;
            let snapshot = payload
                .get("snapshot")
                .filter(|value| value.is_object())
                .ok_or("parallel_resource_snapshot_invalid")?;
            let policy = payload
                .get("policy")
                .filter(|value| value.is_object())
                .ok_or("parallel_scheduler_policy_invalid")?;
            let events = payload
                .get("events")
                .and_then(Value::as_array)
                .filter(|events| (1..=2).contains(&events.len()))
                .ok_or("parallel_event_invalid")?;
            let created_at = payload
                .get("created_at")
                .and_then(Value::as_f64)
                .ok_or("invalid_request")?;
            let mut snapshot = snapshot.clone();
            let policy_json = serde_json::to_string(policy).map_err(|_| "invalid_request")?;
            let tx = db
                .transaction_with_behavior(TransactionBehavior::Immediate)
                .map_err(|_| "parallel_run_write_failed")?;
            let status = tx
                .query_row(
                    "SELECT status FROM parallel_video_runs WHERE run_id=?1",
                    [&run_id],
                    |row| row.get::<_, String>(0),
                )
                .map_err(|_| "parallel_run_not_found")?;
            if !matches!(status.as_str(), "prepared" | "running") {
                return Err("parallel_run_evaluation_state_conflict".to_owned());
            }
            let last: i64 = tx
                .query_row(
                    "SELECT COALESCE(MAX(sequence),0) FROM parallel_video_events WHERE run_id=?1",
                    [&run_id],
                    |row| row.get(0),
                )
                .map_err(|_| "parallel_event_read_failed")?;
            let previous: Option<String> = tx.query_row(
                "SELECT snapshot FROM parallel_video_run_evaluations WHERE run_id=?1 ORDER BY sequence DESC LIMIT 1",
                [&run_id], |row| row.get(0),
            ).optional().map_err(|_| "parallel_run_read_failed")?;
            let previous = previous
                .and_then(|raw| serde_json::from_str::<Value>(&raw).ok())
                .unwrap_or(Value::Null);
            let count = previous["observations"]["sample_count"]
                .as_u64()
                .unwrap_or(0)
                .saturating_add(1);
            let min_available = match (
                previous["observations"]["min_available_memory_bytes"].as_u64(),
                snapshot["available_memory_estimate_bytes"].as_u64(),
            ) {
                (Some(a), Some(b)) => Some(a.min(b)),
                (a, b) => a.or(b),
            };
            let peak_worker_rss = match (
                previous["observations"]["peak_worker_rss_bytes"].as_u64(),
                snapshot["worker_process"]["rss_bytes"].as_u64(),
            ) {
                (Some(a), Some(b)) => Some(a.max(b)),
                (a, b) => a.or(b),
            };
            snapshot["observations"] = json!({"sample_count":count,"min_available_memory_bytes":min_available,"peak_worker_rss_bytes":peak_worker_rss});
            let snapshot_json = serde_json::to_string(&snapshot).map_err(|_| "invalid_request")?;
            for (index, event) in events.iter().enumerate() {
                let expected = last + index as i64 + 1;
                if event.get("schema_version").and_then(Value::as_u64) != Some(1)
                    || event.get("run_id").and_then(Value::as_str) != Some(run_id)
                {
                    return Err("parallel_event_invalid".to_owned());
                }
                let event_type = required_string(event, "event_type", 64)?;
                let expected_type = if index == 0 {
                    "resource_sampled"
                } else {
                    "scheduler_policy_evaluated"
                };
                if event_type != expected_type {
                    return Err("parallel_event_invalid".to_owned());
                }
                let mut event = event.clone();
                event["sequence"] = json!(expected);
                if index == 0 {
                    event["metadata"] = snapshot.clone();
                }
                let event_json = serde_json::to_string(&event).map_err(|_| "invalid_request")?;
                tx.execute(
                    "INSERT INTO parallel_video_events (run_id,sequence,event_type,event,created_at) VALUES (?1,?2,?3,?4,?5)",
                    params![run_id, expected, event_type, event_json, created_at],
                ).map_err(|error| database_error("parallel_event_write_failed", error))?;
            }
            tx.execute(
                "INSERT INTO parallel_video_run_evaluations (run_id,sequence,snapshot,policy,created_at) VALUES (?1,?2,?3,?4,?5)",
                params![run_id,last+events.len() as i64,snapshot_json,policy_json,created_at],
            ).map_err(|_| "parallel_run_write_failed")?;
            tx.execute(
                "UPDATE parallel_video_runs SET updated_at=?1 WHERE run_id=?2",
                params![created_at, run_id],
            )
            .map_err(|_| "parallel_run_write_failed")?;
            tx.commit().map_err(|_| "parallel_run_write_failed")?;
            Ok(json!({"ok":true,"event_sequence":last+events.len() as i64}))
        }
        "parallel_lease_issue" => {
            let run_id = required_string(payload, "run_id", 64)?;
            let task_id = required_string(payload, "task_id", 64)?;
            let lease_id = required_string(payload, "lease_id", 64)?;
            let owner_id = required_string(payload, "owner_id", 128)?;
            let token_hash = required_string(payload, "token_hash", 80)?;
            let snapshot = payload
                .get("snapshot")
                .filter(|value| value.is_object())
                .ok_or("parallel_resource_snapshot_invalid")?;
            let available = snapshot
                .get("available_memory_estimate_bytes")
                .and_then(Value::as_u64);
            let total = snapshot.get("total_memory_bytes").and_then(Value::as_u64);
            if !token_hash.starts_with("sha256:")
                || token_hash.len() != 71
                || !available.is_some_and(|bytes| {
                    bytes >= 4 * 1024_u64.pow(3) && total.is_some_and(|total| bytes >= total / 5)
                })
            {
                return Err("parallel_lease_resources_unavailable".to_owned());
            }
            let now = parallel_now();
            let tx = db
                .transaction_with_behavior(TransactionBehavior::Immediate)
                .map_err(|_| "parallel_run_write_failed")?;
            let run_status: String = tx
                .query_row(
                    "SELECT status FROM parallel_video_runs WHERE run_id=?1",
                    [run_id],
                    |row| row.get(0),
                )
                .map_err(|_| "parallel_run_not_found")?;
            if !matches!(run_status.as_str(), "prepared" | "running") {
                return Err("parallel_run_not_claimable".to_owned());
            }
            let (task_status, envelope): (String, String) = tx.query_row(
                "SELECT status,envelope FROM parallel_video_tasks WHERE run_id=?1 AND task_id=?2",
                params![run_id, task_id], |row| Ok((row.get(0)?, row.get(1)?)),
            ).map_err(|_| "parallel_task_not_found")?;
            if task_status != "planned" {
                return Err("parallel_task_not_claimable".to_owned());
            }
            let envelope: Value =
                serde_json::from_str(&envelope).map_err(|_| "parallel_task_storage_invalid")?;
            let dependencies = envelope
                .get("depends_on_task_ids")
                .and_then(Value::as_array)
                .ok_or("parallel_task_storage_invalid")?;
            for dependency in dependencies {
                let dependency_id = dependency.as_str().ok_or("parallel_task_storage_invalid")?;
                let (status, kind, result): (String, String, Option<String>) = tx.query_row(
                    "SELECT status,kind,result FROM parallel_video_tasks WHERE run_id=?1 AND task_id=?2",
                    params![run_id, dependency_id],
                    |row| Ok((row.get(0)?, row.get(1)?, row.get(2)?)),
                ).map_err(|_| "parallel_task_dependency_not_ready")?;
                if status != "succeeded" {
                    return Err("parallel_task_dependency_not_ready".to_owned());
                }
                if kind == "review_full_clip"
                    && result
                        .as_deref()
                        .and_then(|raw| serde_json::from_str::<Value>(raw).ok())
                        .and_then(|result| result.get("review").cloned())
                        .and_then(|review| review.get("approved").and_then(Value::as_bool))
                        .is_none()
                {
                    return Err("parallel_result_review_invalid".to_owned());
                }
            }
            let busy: i64 = tx.query_row(
                "SELECT COUNT(*) FROM parallel_video_task_leases WHERE status IN ('active','cancel_requested','orphaned','orphaned_cancel')",
                [], |row| row.get(0),
            ).map_err(|_| "parallel_lease_read_failed")?;
            if busy != 0 {
                return Err("parallel_lease_capacity_busy".to_owned());
            }
            let expires_at = now + 30.0;
            tx.execute(
                "INSERT INTO parallel_video_task_leases (lease_id,run_id,task_id,owner_id,token_hash,status,issued_at,heartbeat_at,expires_at) VALUES (?1,?2,?3,?4,?5,'active',?6,?6,?7)",
                params![lease_id, run_id, task_id, owner_id, token_hash, now, expires_at],
            ).map_err(|_| "parallel_lease_write_failed")?;
            tx.execute(
                "UPDATE parallel_video_runs SET status='running',updated_at=?1 WHERE run_id=?2",
                params![now, run_id],
            )
            .map_err(|_| "parallel_run_write_failed")?;
            tx.execute("UPDATE parallel_video_tasks SET status='running',updated_at=?1 WHERE run_id=?2 AND task_id=?3",
                params![now, run_id, task_id]).map_err(|_| "parallel_task_write_failed")?;
            parallel_event(&tx, run_id, None, "resource_sampled", snapshot.clone(), now)?;
            if run_status == "prepared" {
                parallel_event(
                    &tx,
                    run_id,
                    None,
                    "run_started",
                    json!({"status":"running"}),
                    now,
                )?;
            }
            parallel_event(
                &tx,
                run_id,
                Some(task_id),
                "lease_issued",
                json!({"lease_id":lease_id,"owner_id":owner_id,"expires_at":expires_at}),
                now,
            )?;
            parallel_event(
                &tx,
                run_id,
                Some(task_id),
                "task_started",
                json!({"status":"running"}),
                now,
            )?;
            tx.commit().map_err(|_| "parallel_lease_write_failed")?;
            Ok(json!({"ok":true,"claimed":true,"lease_id":lease_id,"expires_at":expires_at}))
        }
        "parallel_lease_heartbeat" | "parallel_lease_cancel_ack" => {
            let lease_id = required_string(payload, "lease_id", 64)?;
            let token = required_string(payload, "token", 128)?;
            let now = parallel_now();
            let tx = db
                .transaction_with_behavior(TransactionBehavior::Immediate)
                .map_err(|_| "parallel_lease_write_failed")?;
            let (run_id, task_id, token_hash, status, expires_at): (String,String,String,String,f64) = tx.query_row(
                "SELECT run_id,task_id,token_hash,status,expires_at FROM parallel_video_task_leases WHERE lease_id=?1",
                [lease_id], |row| Ok((row.get(0)?,row.get(1)?,row.get(2)?,row.get(3)?,row.get(4)?)),
            ).map_err(|_| "parallel_lease_not_found")?;
            if !parallel_token_matches(token, &token_hash) {
                return Err("parallel_lease_access_denied".to_owned());
            }
            if operation == "parallel_lease_heartbeat" {
                if !matches!(status.as_str(), "active" | "cancel_requested") || now >= expires_at {
                    return Err("parallel_lease_expired".to_owned());
                }
                let next_expiry = if status == "active" {
                    now + 30.0
                } else {
                    expires_at
                };
                tx.execute(
                    "UPDATE parallel_video_task_leases SET heartbeat_at=?1,expires_at=?2 WHERE lease_id=?3",
                    params![now,next_expiry,lease_id],
                ).map_err(|_| "parallel_lease_write_failed")?;
                parallel_event(
                    &tx,
                    &run_id,
                    Some(&task_id),
                    "lease_heartbeat",
                    json!({"lease_id":lease_id,"status":status,"expires_at":next_expiry}),
                    now,
                )?;
                tx.commit().map_err(|_| "parallel_lease_write_failed")?;
                return Ok(json!({"ok":true,"status":status,"expires_at":next_expiry}));
            }
            if !matches!(
                status.as_str(),
                "cancel_requested" | "orphaned" | "orphaned_cancel"
            ) {
                return Err("parallel_lease_state_conflict".to_owned());
            }
            let cancelled = status != "orphaned";
            let task_terminal = if cancelled {
                "cancelled"
            } else {
                "interrupted"
            };
            tx.execute("UPDATE parallel_video_task_leases SET status='stopped',ended_at=?1 WHERE lease_id=?2",
                params![now,lease_id]).map_err(|_| "parallel_lease_write_failed")?;
            tx.execute("UPDATE parallel_video_tasks SET status=?1,updated_at=?2 WHERE run_id=?3 AND task_id=?4",
                params![task_terminal,now,run_id,task_id]).map_err(|_| "parallel_task_write_failed")?;
            parallel_event(
                &tx,
                &run_id,
                Some(&task_id),
                "lease_stopped",
                json!({"lease_id":lease_id,"status":task_terminal}),
                now,
            )?;
            let remaining: i64 = tx.query_row(
                "SELECT COUNT(*) FROM parallel_video_task_leases WHERE run_id=?1 AND status IN ('active','cancel_requested','orphaned','orphaned_cancel')",
                [&run_id], |row| row.get(0),
            ).map_err(|_| "parallel_lease_read_failed")?;
            if remaining == 0 && cancelled {
                let terminal = "cancelled";
                tx.execute(
                    "UPDATE parallel_video_runs SET status=?1,updated_at=?2 WHERE run_id=?3 AND status IN ('cancelling','recovery_required')",
                    params![terminal,now,run_id],
                ).map_err(|_| "parallel_run_write_failed")?;
                parallel_event(
                    &tx,
                    &run_id,
                    None,
                    "run_terminal",
                    json!({"status":terminal}),
                    now,
                )?;
            }
            tx.commit().map_err(|_| "parallel_lease_write_failed")?;
            Ok(json!({"ok":true,"status":"stopped"}))
        }
        "parallel_leases_reconcile" => {
            let now = parallel_now();
            let run_filter = payload.get("run_id").and_then(Value::as_str);
            let restart = payload.get("restart").and_then(Value::as_bool) == Some(true);
            let tx = db
                .transaction_with_behavior(TransactionBehavior::Immediate)
                .map_err(|_| "parallel_lease_write_failed")?;
            let expired = {
                let mut stmt = tx
                    .prepare(
                        "SELECT lease_id,run_id,task_id,status FROM parallel_video_task_leases
                     WHERE status IN ('active','cancel_requested') AND (expires_at<=?1 OR ?3=1)
                     AND (?2 IS NULL OR run_id=?2) ORDER BY expires_at",
                    )
                    .map_err(|_| "parallel_lease_read_failed")?;
                let rows = stmt
                    .query_map(params![now, run_filter, restart], |row| {
                        Ok((
                            row.get::<_, String>(0)?,
                            row.get::<_, String>(1)?,
                            row.get::<_, String>(2)?,
                            row.get::<_, String>(3)?,
                        ))
                    })
                    .map_err(|_| "parallel_lease_read_failed")?;
                rows.collect::<Result<Vec<_>, _>>()
                    .map_err(|_| "parallel_lease_read_failed")?
            };
            for (lease_id, run_id, task_id, status) in &expired {
                let orphan = if status == "cancel_requested" {
                    "orphaned_cancel"
                } else {
                    "orphaned"
                };
                tx.execute(
                    "UPDATE parallel_video_task_leases SET status=?1 WHERE lease_id=?2",
                    params![orphan, lease_id],
                )
                .map_err(|_| "parallel_lease_write_failed")?;
                tx.execute("UPDATE parallel_video_tasks SET status='interrupted',updated_at=?1 WHERE run_id=?2 AND task_id=?3",
                    params![now,run_id,task_id]).map_err(|_| "parallel_task_write_failed")?;
                tx.execute("UPDATE parallel_video_runs SET status='recovery_required',updated_at=?1 WHERE run_id=?2",
                    params![now,run_id]).map_err(|_| "parallel_run_write_failed")?;
                parallel_event(
                    &tx,
                    run_id,
                    Some(task_id),
                    "lease_orphaned",
                    json!({"lease_id":lease_id,"previous_status":status}),
                    now,
                )?;
                let planned = {
                    let mut stmt = tx.prepare(
                        "SELECT task_id FROM parallel_video_tasks WHERE run_id=?1 AND status='planned' ORDER BY task_id"
                    ).map_err(|_| "parallel_task_read_failed")?;
                    let rows = stmt
                        .query_map([run_id], |row| row.get::<_, String>(0))
                        .map_err(|_| "parallel_task_read_failed")?;
                    rows.collect::<Result<Vec<_>, _>>()
                        .map_err(|_| "parallel_task_read_failed")?
                };
                for planned_id in planned {
                    tx.execute("UPDATE parallel_video_tasks SET status='cancelled',updated_at=?1 WHERE run_id=?2 AND task_id=?3",
                        params![now,run_id,planned_id]).map_err(|_| "parallel_task_write_failed")?;
                    parallel_event(
                        &tx,
                        run_id,
                        Some(&planned_id),
                        "task_cancelled",
                        json!({"reason":if restart {"application_restarted"} else {"worker_lease_expired"}}),
                        now,
                    )?;
                }
                parallel_event(
                    &tx,
                    run_id,
                    None,
                    "run_recovery_required",
                    json!({"reason":if restart {"application_restarted"} else {"worker_lease_expired"}}),
                    now,
                )?;
            }
            tx.commit().map_err(|_| "parallel_lease_write_failed")?;
            Ok(json!({"ok":true,"orphaned_count":expired.len()}))
        }
        "parallel_task_claim_attempt" => {
            let run_id = required_string(payload, "run_id", 64)?;
            let task_id = required_string(payload, "task_id", 64)?;
            let snapshot = payload
                .get("snapshot")
                .filter(|value| value.is_object())
                .ok_or("parallel_resource_snapshot_invalid")?;
            let now = payload
                .get("created_at")
                .and_then(Value::as_f64)
                .ok_or("invalid_request")?;
            let tx = db
                .transaction_with_behavior(TransactionBehavior::Immediate)
                .map_err(|_| "parallel_run_write_failed")?;
            let run_status = tx
                .query_row(
                    "SELECT status FROM parallel_video_runs WHERE run_id=?1",
                    [&run_id],
                    |row| row.get::<_, String>(0),
                )
                .map_err(|_| "parallel_run_not_found")?;
            let (task_status, task_envelope) = tx
                .query_row(
                    "SELECT status,envelope FROM parallel_video_tasks WHERE run_id=?1 AND task_id=?2",
                    params![run_id, task_id],
                    |row| Ok((row.get::<_, String>(0)?, row.get::<_, String>(1)?)),
                )
                .map_err(|_| "parallel_task_not_found")?;
            let task_envelope: Value = serde_json::from_str(&task_envelope)
                .map_err(|_| "parallel_task_storage_invalid")?;
            let dependencies = task_envelope
                .get("depends_on_task_ids")
                .and_then(Value::as_array)
                .ok_or("parallel_task_storage_invalid")?;
            let mut dependencies_ready = true;
            let mut review_gate_failed = false;
            for dependency in dependencies {
                let dependency_id = dependency.as_str().ok_or("parallel_task_storage_invalid")?;
                let dependency_row = tx
                    .query_row(
                        "SELECT status,kind,result FROM parallel_video_tasks WHERE run_id=?1 AND task_id=?2",
                        params![run_id, dependency_id],
                        |row| Ok((row.get::<_, String>(0)?, row.get::<_, String>(1)?, row.get::<_, Option<String>>(2)?)),
                    )
                    .optional()
                    .map_err(|_| "parallel_task_read_failed")?;
                let Some((dependency_status, dependency_kind, dependency_result)) = dependency_row
                else {
                    dependencies_ready = false;
                    break;
                };
                if dependency_status != "succeeded" {
                    dependencies_ready = false;
                    break;
                }
                if dependency_kind == "review_full_clip" {
                    let approved = dependency_result
                        .as_deref()
                        .and_then(|raw| serde_json::from_str::<Value>(raw).ok())
                        .and_then(|result| result.get("review").cloned())
                        .and_then(|review| review.get("approved").and_then(Value::as_bool));
                    if approved.is_none() {
                        dependencies_ready = false;
                        review_gate_failed = true;
                        break;
                    }
                }
            }
            let active_task_count: i64 = tx
                .query_row(
                    "SELECT COUNT(*) FROM parallel_video_tasks WHERE run_id=?1 AND status='running'",
                    [&run_id],
                    |row| row.get(0),
                )
                .map_err(|_| "parallel_task_read_failed")?;
            let reason = if run_status != "running" {
                "run_not_running"
            } else if task_status != "planned" {
                "task_not_planned"
            } else if review_gate_failed {
                "review_not_approved"
            } else if !dependencies_ready {
                "dependencies_not_complete"
            } else if active_task_count > 0 {
                "ltx25_single_task_limit"
            } else {
                // No lease may be issued until a reviewed activation path exists.
                "dispatch_disabled"
            };
            let last: i64 = tx
                .query_row(
                    "SELECT COALESCE(MAX(sequence),0) FROM parallel_video_events WHERE run_id=?1",
                    [&run_id],
                    |row| row.get(0),
                )
                .map_err(|_| "parallel_event_read_failed")?;
            let resource_event = json!({"schema_version":1,"run_id":run_id,"sequence":last+1,"event_type":"resource_sampled","timestamp_unix_seconds":now,"metadata":snapshot});
            let denied_event = json!({"schema_version":1,"run_id":run_id,"task_id":task_id,"sequence":last+2,"event_type":"task_claim_denied","timestamp_unix_seconds":now,"metadata":{"reason":reason,"run_status":run_status,"task_status":task_status,"dependencies_ready":dependencies_ready,"review_gate_failed":review_gate_failed,"active_task_count":active_task_count,"lease_issued":false}});
            for (event, event_type) in [
                (&resource_event, "resource_sampled"),
                (&denied_event, "task_claim_denied"),
            ] {
                let serialized = serde_json::to_string(event).map_err(|_| "invalid_request")?;
                tx.execute(
                    "INSERT INTO parallel_video_events (run_id,sequence,event_type,event,created_at) VALUES (?1,?2,?3,?4,?5)",
                    params![run_id, event["sequence"].as_i64().ok_or("parallel_event_invalid")?, event_type, serialized, now],
                ).map_err(|error| database_error("parallel_event_write_failed", error))?;
            }
            tx.execute(
                "UPDATE parallel_video_runs SET updated_at=?1 WHERE run_id=?2",
                params![now, run_id],
            )
            .map_err(|_| "parallel_run_write_failed")?;
            tx.commit().map_err(|_| "parallel_run_write_failed")?;
            Ok(json!({"ok":true,"claimed":false,"reason":reason,"event_sequence":last+2}))
        }
        "parallel_task_lease_context" | "parallel_task_progress" | "parallel_artifact_record" => {
            let run_id = required_string(payload, "run_id", 64)?;
            let task_id = required_string(payload, "task_id", 64)?;
            let lease_id = required_string(payload, "lease_id", 64)?;
            let token = required_string(payload, "token", 128)?;
            let tx = db
                .transaction_with_behavior(TransactionBehavior::Immediate)
                .map_err(|_| "parallel_lease_write_failed")?;
            let task = parallel_active_task(&tx, run_id, task_id, lease_id, token)?;
            if operation == "parallel_task_progress" {
                if let Some(gpu) = payload.get("gpu_sample").filter(|value| value.is_object()) {
                    if task["kind"] != "generate_full_clip" { return Err("parallel_gpu_sample_invalid".into()); }
                    let bytes = |key: &str| gpu[key].as_u64().filter(|n| *n <= (1_u64 << 50));
                    let (Some(active), Some(cache), Some(peak), Some(limit), Some(count)) =
                        (bytes("active_bytes"), bytes("cache_bytes"), bytes("peak_bytes"),
                         bytes("recommended_bytes"), gpu["process_count"].as_u64()) else {
                        return Err("parallel_gpu_sample_invalid".into());
                    };
                    if limit == 0 || !(1..=2).contains(&count) { return Err("parallel_gpu_sample_invalid".into()); }
                    parallel_event(&tx, run_id, Some(task_id), "task_gpu_sample", json!({
                        "active_bytes":active,"cache_bytes":cache,"peak_bytes":peak,
                        "recommended_bytes":limit,"process_count":count
                    }), parallel_now())?;
                    tx.commit().map_err(|_| "parallel_event_write_failed")?;
                    return Ok(json!({"ok":true}));
                }
                if let Some(profile) = payload.get("profile").filter(|value| value.is_object()) {
                    if task["kind"] != "generate_full_clip" { return Err("parallel_profile_invalid".into()); }
                    let phase = profile["phase"].as_str().filter(|phase|
                        matches!(*phase, "model_load" | "prompt_encoding" | "asset_handoff"))
                        .ok_or("parallel_profile_invalid")?;
                    let seconds = profile["seconds"].as_f64().filter(|n| n.is_finite() && *n >= 0.0 && *n <= 86400.0)
                        .ok_or("parallel_profile_invalid")?;
                    parallel_event(&tx, run_id, Some(task_id), "task_profile",
                        json!({"phase":phase,"seconds":seconds}), parallel_now())?;
                    tx.commit().map_err(|_| "parallel_event_write_failed")?;
                    return Ok(json!({"ok":true}));
                }
                let percent = payload["percent"]
                    .as_u64()
                    .filter(|n| *n <= 100)
                    .ok_or("parallel_progress_invalid")?;
                let phase = match task["kind"].as_str() {
                    Some("generate_full_clip") => "render",
                    Some("review_full_clip") => "review",
                    Some("finalize_export") => "export",
                    _ => return Err("parallel_progress_invalid".to_owned()),
                };
                let operation = payload["operation"].as_str().unwrap_or(phase);
                if operation != phase
                    && !(phase == "render"
                        && matches!(
                            operation,
                            "render_serial"
                                | "render_parallel"
                                | "render_audio"
                                | "render_assemble"
                        ))
                    && !(phase == "review"
                        && matches!(
                            operation,
                            "retake"
                                | "retake_overlap"
                                | "recheck"
                                | "review_probe"
                                | "review_parallel"
                                | "review_serial"
                                | "review_seams"
                                | "repair_seams"
                                | "recheck_seams"
                        ))
                {
                    return Err("parallel_progress_invalid".to_owned());
                }
                let attempt = payload["attempt"]
                    .as_u64()
                    .filter(|n| *n <= 10)
                    .unwrap_or(0);
                let mut measurement = if matches!(
                    operation,
                    "review_probe" | "review_parallel" | "review_serial"
                ) {
                    let seconds = |key: &str| {
                        payload["review_measurement"][key]
                            .as_f64()
                            .filter(|n| n.is_finite() && *n >= 0.0 && *n <= 86400.0)
                    };
                    json!({"serial_batch_seconds":seconds("serial_batch_seconds"),
                           "parallel_pair_seconds":seconds("parallel_pair_seconds")})
                } else if operation == "recheck"
                    && payload["review_measurement"]["overlap_seconds"].is_number()
                {
                    let measurement = &payload["review_measurement"];
                    let seconds = |key: &str| {
                        measurement[key]
                            .as_f64()
                            .filter(|n| n.is_finite() && *n >= 0.0 && *n <= 86400.0)
                    };
                    json!({"serial_estimate_seconds":seconds("serial_estimate_seconds"),
                           "overlap_seconds":seconds("overlap_seconds"),
                           "overlap_accepted":measurement["overlap_accepted"].as_bool(),
                           "render_peak_delta_bytes":measurement["render_peak_delta_bytes"].as_u64()})
                } else {
                    Value::Null
                };
                if let Some(detail) = payload["review_measurement"]["frame_detail"].as_object() {
                    let number = |key: &str| detail.get(key).and_then(Value::as_u64).filter(|n| *n <= 10_000_000);
                    let kind = detail.get("kind").and_then(Value::as_str);
                    let unit = detail.get("unit").and_then(Value::as_str);
                    if let (Some(completed), Some(total), Some(start), Some(end), Some(version),
                            Some(target_start), Some(target_end)) =
                        (number("completed"), number("total"), number("start_frame"), number("end_frame"),
                         number("version"), number("target_start_frame").or(number("start_frame")),
                         number("target_end_frame").or(number("end_frame")))
                    {
                        if completed > total || start >= end || target_start >= target_end
                            || !(1..=3).contains(&version)
                            || !matches!(kind, Some("review" | "retake" | "render_estimate"))
                            || !matches!(unit, Some("pairs" | "frames" | "steps"))
                        {
                            return Err("parallel_progress_invalid".to_owned());
                        }
                        if !measurement.is_object() { measurement = json!({}); }
                        measurement["frame_detail"] = json!({"kind":kind,"unit":unit,"completed":completed,
                            "total":total,"start_frame":start,"end_frame":end,"version":version,
                            "target_start_frame":target_start,"target_end_frame":target_end});
                    }
                }
                parallel_event(
                    &tx,
                    run_id,
                    Some(task_id),
                    "task_progress",
                    json!({"phase":phase,"operation":operation,"percent":percent,"attempt":attempt,"review_measurement":measurement}),
                    parallel_now(),
                )?;
                tx.commit()
                    .map_err(|error| database_error("parallel_event_write_failed", error))?;
                return Ok(json!({"ok":true}));
            }
            if operation == "parallel_task_lease_context" {
                tx.commit().map_err(|_| "parallel_lease_write_failed")?;
                return Ok(json!({"ok":true,"task":task}));
            }
            let stem = match task.get("kind").and_then(Value::as_str) {
                Some("generate_full_clip") => "candidate",
                Some("review_full_clip") => "reviewed",
                Some("finalize_export") => "export",
                _ => return Err("parallel_artifact_scope_invalid".to_owned()),
            };
            let content_hash = required_string(payload, "content_hash", 80)?;
            if !content_hash.starts_with("sha256:")
                || content_hash.len() != 71
                || !content_hash[7..]
                    .bytes()
                    .all(|byte| byte.is_ascii_hexdigit())
            {
                return Err("parallel_artifact_hash_invalid".to_owned());
            }
            let asset_id = format!("{stem}:{run_id}:{task_id}");
            let filename = if stem == "export" {
                format!("export-{run_id}.mp4")
            } else if stem == "reviewed" {
                "reviewed.mp4".to_owned()
            } else {
                "candidate.mp4".to_owned()
            };
            let relative_path = format!("parallel-video/runs/{run_id}/{task_id}/{filename}");
            let now = parallel_now();
            tx.execute(
                "INSERT INTO parallel_video_artifacts (asset_id,run_id,task_id,content_hash,relative_path,created_at) VALUES (?1,?2,?3,?4,?5,?6)",
                params![asset_id,run_id,task_id,content_hash,relative_path,now],
            ).map_err(|_| "parallel_artifact_write_failed")?;
            parallel_event(
                &tx,
                run_id,
                Some(task_id),
                "artifact_stored",
                json!({"asset_id":asset_id,"content_hash":content_hash}),
                now,
            )?;
            tx.commit().map_err(|_| "parallel_artifact_write_failed")?;
            Ok(json!({"ok":true,"asset_ref":{"asset_id":asset_id,"content_hash":content_hash}}))
        }
        "parallel_task_asset_authorize" => {
            let run_id = required_string(payload, "run_id", 64)?;
            let task_id = required_string(payload, "task_id", 64)?;
            let asset_id = required_string(payload, "asset_id", 160)?;
            let content_hash = required_string(payload, "content_hash", 80)?;
            let lease_id = required_string(payload, "lease_id", 64)?;
            let token = required_string(payload, "token", 128)?;
            let now = payload
                .get("created_at")
                .and_then(Value::as_f64)
                .ok_or("invalid_request")?;
            let tx = db
                .transaction_with_behavior(TransactionBehavior::Immediate)
                .map_err(|_| "parallel_task_read_failed")?;
            let run_status: String = tx
                .query_row(
                    "SELECT status FROM parallel_video_runs WHERE run_id=?1",
                    [&run_id],
                    |row| row.get(0),
                )
                .map_err(|_| "parallel_run_not_found")?;
            let (task_status, envelope): (String, String) = tx
                .query_row(
                    "SELECT status,envelope FROM parallel_video_tasks WHERE run_id=?1 AND task_id=?2",
                    params![run_id, task_id],
                    |row| Ok((row.get(0)?, row.get(1)?)),
                )
                .map_err(|_| "parallel_task_not_found")?;
            if run_status != "running" || task_status != "running" {
                return Err("parallel_task_asset_access_denied".to_owned());
            }
            let (token_hash, lease_status, expires_at): (String,String,f64) = tx.query_row(
                "SELECT token_hash,status,expires_at FROM parallel_video_task_leases WHERE lease_id=?1 AND run_id=?2 AND task_id=?3",
                params![lease_id,run_id,task_id], |row| Ok((row.get(0)?,row.get(1)?,row.get(2)?)),
            ).map_err(|_| "parallel_task_asset_access_denied")?;
            if lease_status != "active"
                || expires_at <= parallel_now()
                || !parallel_token_matches(token, &token_hash)
            {
                return Err("parallel_task_asset_access_denied".to_owned());
            }
            let envelope: Value =
                serde_json::from_str(&envelope).map_err(|_| "parallel_task_storage_invalid")?;
            let permitted = envelope
                .get("input_refs")
                .and_then(Value::as_array)
                .is_some_and(|refs| {
                    refs.iter().any(|reference| {
                        reference.get("asset_id").and_then(Value::as_str) == Some(asset_id)
                            && reference.get("content_hash").and_then(Value::as_str)
                                == Some(content_hash)
                    })
                });
            if !permitted {
                return Err("parallel_task_asset_access_denied".to_owned());
            }
            let sequence: i64 = tx
                .query_row(
                    "SELECT COALESCE(MAX(sequence),0)+1 FROM parallel_video_events WHERE run_id=?1",
                    [&run_id],
                    |row| row.get(0),
                )
                .map_err(|_| "parallel_event_read_failed")?;
            let event = json!({"schema_version":1,"run_id":run_id,"task_id":task_id,"sequence":sequence,"event_type":"task_asset_accessed","timestamp_unix_seconds":now,"metadata":{"asset_id":asset_id,"content_hash":content_hash}});
            let event_json = serde_json::to_string(&event).map_err(|_| "invalid_request")?;
            tx.execute(
                "INSERT INTO parallel_video_events (run_id,sequence,event_type,event,created_at) VALUES (?1,?2,'task_asset_accessed',?3,?4)",
                params![run_id, sequence, event_json, now],
            )
            .map_err(|error| database_error("parallel_event_write_failed", error))?;
            tx.commit().map_err(|_| "parallel_task_read_failed")?;
            Ok(json!({"ok":true,"authorized":true}))
        }
        "parallel_task_accept_result" => {
            let run_id = required_string(payload, "run_id", 64)?;
            let task_id = required_string(payload, "task_id", 64)?;
            let status = required_string(payload, "status", 16)?;
            let lease_id = required_string(payload, "lease_id", 64)?;
            let lease_token = required_string(payload, "lease_token", 128)?;
            if !matches!(status, "succeeded" | "failed") {
                return Err("parallel_result_status_invalid".to_owned());
            }
            let result = payload
                .get("result")
                .filter(|value| value.is_object())
                .ok_or("parallel_result_invalid")?;
            let now = std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .unwrap_or_default()
                .as_secs() as f64;
            let result_json =
                serde_json::to_string(result).map_err(|_| "parallel_result_invalid")?;
            let tx = db
                .transaction_with_behavior(TransactionBehavior::Immediate)
                .map_err(|_| "parallel_task_write_failed")?;
            let run_status = tx
                .query_row(
                    "SELECT status FROM parallel_video_runs WHERE run_id=?1",
                    [&run_id],
                    |row| row.get::<_, String>(0),
                )
                .map_err(|_| "parallel_run_not_found")?;
            let (task_status, envelope, stored_result) = tx
                .query_row("SELECT status,envelope,result FROM parallel_video_tasks WHERE run_id=?1 AND task_id=?2", params![run_id, task_id], |row| Ok((row.get::<_, String>(0)?,row.get::<_, String>(1)?,row.get::<_, Option<String>>(2)?)))
                .map_err(|_| "parallel_task_not_found")?;
            let envelope: Value =
                serde_json::from_str(&envelope).map_err(|_| "parallel_task_storage_invalid")?;
            if result.get("run_id").and_then(Value::as_str) != Some(run_id)
                || result.get("task_id").and_then(Value::as_str) != Some(task_id)
                || result.get("idempotency_key") != envelope.get("idempotency_key")
                || result.get("plan_ref") != envelope.get("plan_ref")
                || result.get("status").and_then(Value::as_str) != Some(status)
            {
                return Err("parallel_result_scope_mismatch".to_owned());
            }
            let (lease_hash, lease_status, lease_expiry): (String,String,f64) = tx.query_row(
                "SELECT token_hash,status,expires_at FROM parallel_video_task_leases WHERE lease_id=?1 AND run_id=?2 AND task_id=?3",
                params![lease_id,run_id,task_id], |row| Ok((row.get(0)?,row.get(1)?,row.get(2)?)),
            ).map_err(|_| "parallel_lease_access_denied")?;
            if !parallel_token_matches(lease_token, &lease_hash) {
                return Err("parallel_lease_access_denied".to_owned());
            }
            if task_status != "running" {
                if matches!(task_status.as_str(), "succeeded" | "failed")
                    && lease_status == "completed"
                    && task_status == status
                    && stored_result
                        .as_deref()
                        .and_then(|raw| serde_json::from_str::<Value>(raw).ok())
                        .as_ref()
                        == Some(result)
                {
                    tx.commit().map_err(|_| "parallel_task_write_failed")?;
                    return Ok(json!({"ok":true,"status":status,"already_accepted":true}));
                }
                return Err("parallel_task_state_conflict".to_owned());
            }
            if run_status != "running" {
                return Err("parallel_run_not_running".to_owned());
            }
            if lease_status != "active" || lease_expiry <= now {
                return Err("parallel_lease_expired".to_owned());
            }
            let updated = tx
                .execute("UPDATE parallel_video_tasks SET status=?1,result=?2,updated_at=?3 WHERE run_id=?4 AND task_id=?5 AND status='running'", params![status, result_json, now, run_id, task_id])
                .map_err(|_| "parallel_task_write_failed")?;
            if updated != 1 {
                return Err("parallel_task_state_conflict".to_owned());
            }
            tx.execute(
                "UPDATE parallel_video_task_leases SET status='completed',ended_at=?1 WHERE lease_id=?2 AND status='active'",
                params![now,lease_id],
            ).map_err(|_| "parallel_lease_write_failed")?;
            let mut sequence: i64 = tx
                .query_row(
                    "SELECT COALESCE(MAX(sequence),0)+1 FROM parallel_video_events WHERE run_id=?1",
                    [&run_id],
                    |row| row.get(0),
                )
                .map_err(|_| "parallel_event_read_failed")?;
            let event_type = if status == "succeeded" {
                "task_succeeded"
            } else {
                "task_failed"
            };
            let event = json!({"schema_version":1,"run_id":run_id,"task_id":task_id,"sequence":sequence,"event_type":event_type,"timestamp_unix_seconds":now,"metadata":{"status":status}});
            let event_json = serde_json::to_string(&event).map_err(|_| "invalid_request")?;
            tx.execute("INSERT INTO parallel_video_events (run_id,sequence,event_type,event,created_at) VALUES (?1,?2,?3,?4,?5)", params![run_id, sequence, event_type, event_json, now])
                .map_err(|error| database_error("parallel_event_write_failed", error))?;
            sequence += 1;
            let released = json!({"schema_version":1,"run_id":run_id,"task_id":task_id,"sequence":sequence,
                "event_type":"lease_completed","timestamp_unix_seconds":now,"metadata":{"lease_id":lease_id}});
            let released_json = serde_json::to_string(&released).map_err(|_| "invalid_request")?;
            tx.execute(
                "INSERT INTO parallel_video_events (run_id,sequence,event_type,event,created_at) VALUES (?1,?2,'lease_completed',?3,?4)",
                params![run_id,sequence,released_json,now],
            ).map_err(|error| database_error("parallel_event_write_failed", error))?;
            let mut run_status_after = "running";
            if status == "failed" {
                tx.execute(
                    "UPDATE parallel_video_runs SET status='failed',updated_at=?1 WHERE run_id=?2 AND status='running'",
                    params![now, run_id],
                ).map_err(|_| "parallel_run_write_failed")?;
                let cancelled_task_ids = {
                    let mut statement = tx.prepare(
                        "SELECT task_id FROM parallel_video_tasks WHERE run_id=?1 AND status='planned' ORDER BY task_id",
                    ).map_err(|_| "parallel_task_read_failed")?;
                    let rows = statement
                        .query_map([&run_id], |row| row.get::<_, String>(0))
                        .map_err(|_| "parallel_task_read_failed")?;
                    rows.collect::<Result<Vec<_>, _>>()
                        .map_err(|_| "parallel_task_read_failed")?
                };
                tx.execute(
                    "UPDATE parallel_video_tasks SET status='cancelled',updated_at=?1 WHERE run_id=?2 AND status='planned'",
                    params![now, run_id],
                ).map_err(|_| "parallel_task_write_failed")?;
                for cancelled_task_id in cancelled_task_ids {
                    sequence += 1;
                    let cancelled = json!({"schema_version":1,"run_id":run_id,"task_id":cancelled_task_id,"sequence":sequence,"event_type":"task_cancelled","timestamp_unix_seconds":now,"metadata":{"reason":"upstream_task_failed"}});
                    let serialized =
                        serde_json::to_string(&cancelled).map_err(|_| "invalid_request")?;
                    tx.execute(
                        "INSERT INTO parallel_video_events (run_id,sequence,event_type,event,created_at) VALUES (?1,?2,'task_cancelled',?3,?4)",
                        params![run_id, sequence, serialized, now],
                    ).map_err(|error| database_error("parallel_event_write_failed", error))?;
                }
                sequence += 1;
                let terminal = json!({"schema_version":1,"run_id":run_id,"sequence":sequence,"event_type":"run_terminal","timestamp_unix_seconds":now,"metadata":{"status":"failed","failed_task_id":task_id}});
                let serialized = serde_json::to_string(&terminal).map_err(|_| "invalid_request")?;
                tx.execute(
                    "INSERT INTO parallel_video_events (run_id,sequence,event_type,event,created_at) VALUES (?1,?2,'run_terminal',?3,?4)",
                    params![run_id, sequence, serialized, now],
                ).map_err(|error| database_error("parallel_event_write_failed", error))?;
                run_status_after = "failed";
            } else if envelope.get("kind").and_then(Value::as_str) == Some("finalize_export") {
                let dependencies = envelope
                    .get("depends_on_task_ids")
                    .and_then(Value::as_array)
                    .ok_or("parallel_task_storage_invalid")?;
                let mut reviewed_result = None;
                for dependency in dependencies {
                    let dependency_id =
                        dependency.as_str().ok_or("parallel_task_storage_invalid")?;
                    let (dependency_status, dependency_kind, dependency_result) = tx
                        .query_row(
                            "SELECT status,kind,result FROM parallel_video_tasks WHERE run_id=?1 AND task_id=?2",
                            params![run_id, dependency_id],
                            |row| Ok((row.get::<_, String>(0)?, row.get::<_, String>(1)?, row.get::<_, Option<String>>(2)?)),
                        )
                        .optional()
                        .map_err(|_| "parallel_task_read_failed")?
                        .ok_or("parallel_task_dependency_not_ready")?;
                    if dependency_status != "succeeded" {
                        return Err("parallel_task_dependency_not_ready".to_owned());
                    }
                    if dependency_kind == "review_full_clip" {
                        let review = dependency_result
                            .as_deref()
                            .and_then(|raw| serde_json::from_str::<Value>(raw).ok())
                            .filter(|result| result["review"]["approved"].as_bool().is_some());
                        if review.is_none() {
                            return Err("parallel_result_review_invalid".to_owned());
                        }
                        reviewed_result = review;
                    }
                }
                let reviewed = reviewed_result.ok_or("parallel_result_review_invalid")?;
                let review = &reviewed["review"];
                let project_id = required_string(result, "project_id", 128)?;
                let export = result.get("export").ok_or("parallel_export_invalid")?;
                let manifest_json: String = tx
                    .query_row(
                        "SELECT manifest FROM video_projects WHERE id=?1",
                        [&project_id],
                        |row| row.get(0),
                    )
                    .map_err(|_| "parallel_export_project_missing")?;
                let mut manifest: Value =
                    serde_json::from_str(&manifest_json).map_err(|_| "parallel_export_invalid")?;
                let path = result["export_path"]
                    .as_str()
                    .ok_or("parallel_export_invalid")?;
                let snapshot = &result["generation_snapshot"];
                let fps = snapshot["frame_rate"]
                    .as_f64()
                    .filter(|n| *n > 0.0)
                    .ok_or("parallel_export_invalid")?;
                let timestamps = |key: &str| -> Vec<Value> {
                    reviewed["repair"][key]
                        .as_array()
                        .into_iter()
                        .flatten()
                        .filter_map(|r| {
                            Some(json!({"start_seconds":r["start"].as_u64()? as f64 / fps,
                                    "end_seconds":r["end"].as_u64()? as f64 / fps}))
                        })
                        .collect()
                };
                let adjusted_timestamps = timestamps("adjusted_ranges");
                let unapproved_timestamps = timestamps("unresolved_ranges");
                let audio_ok = export["audio_requested"] != true
                    || (export["audio_source"] == "rendered"
                        && export["audio_status"] == "reviewed"
                        && export["audio_score"].as_u64().is_some_and(|n| n >= 95));
                let subtitles_ok = snapshot["manifest"]["subtitles_requested"] != true
                    || export["subtitle_source"] == "embedded";
                let quality_status = if review["approved"] == true && audio_ok && subtitles_ok {
                    "passed"
                } else {
                    "attention"
                };
                let subtitle_path = if export["subtitle_source"] == "embedded" {
                    path.to_owned()
                } else { String::new() };
                let entry = json!({
                    "path":path,"created_at":now,"created_by":"tara",
                    "execution_mode":"parallel","run_id":run_id,"generation_snapshot":snapshot,"quality_review":{
                        "status":quality_status,"approved":review["approved"],"review_available":review["review_available"],"score":review["score"],"prompt_match_score":review["prompt_match_score"],
                        "prompt_match_threshold":review["prompt_match_threshold"],"approval_percent":review["approval_percent"],
                        "transitions_checked":review["transitions_checked"],"repair":reviewed["repair"],"continuity":reviewed["continuity"],
                        "object_provenance_status":review["object_provenance_status"],
                        "pixel_text_check":export["pixel_text_check"],
                        "frame_rate":fps,"adjusted_timestamps":adjusted_timestamps,"unapproved_timestamps":unapproved_timestamps,"audio_score":export["audio_score"],
                        "subtitle_score":export["subtitle_score"],"audio_review":{"status":export["audio_status"],"track_source":export["audio_source"],"speech_status":export["speech_status"],"soundscape":export["soundscape"]},
                        "embedded_tracks":if export["subtitle_source"] == "embedded" { json!(["video","audio","subtitle"]) } else { json!(["video","audio"]) },
                        "single_file_export":path
                    },"subtitle_track":export["subtitle_track"],"subtitle_path":subtitle_path
                });
                let object = manifest.as_object_mut().ok_or("parallel_export_invalid")?;
                let exports = object
                    .entry("exports")
                    .or_insert_with(|| json!([]))
                    .as_array_mut()
                    .ok_or("parallel_export_invalid")?;
                exports.push(entry);
                let manifest_json =
                    serde_json::to_string(&manifest).map_err(|_| "parallel_export_invalid")?;
                let changed = tx.execute("UPDATE video_projects SET manifest=?1,status='generated',updated_at=?2 WHERE id=?3",
                    params![manifest_json,now,project_id]).map_err(|_| "parallel_export_register_failed")?;
                if changed != 1 {
                    return Err("parallel_export_project_missing".to_owned());
                }
                sequence += 1;
                let registered = json!({"schema_version":1,"run_id":run_id,"task_id":task_id,"sequence":sequence,
                    "event_type":"export_registered","timestamp_unix_seconds":now,"metadata":{"project_id":project_id}});
                tx.execute("INSERT INTO parallel_video_events (run_id,sequence,event_type,event,created_at) VALUES (?1,?2,'export_registered',?3,?4)",
                    params![run_id,sequence,serde_json::to_string(&registered).map_err(|_| "invalid_request")?,now])
                    .map_err(|error| database_error("parallel_event_write_failed", error))?;
                tx.execute(
                    "UPDATE parallel_video_runs SET status='complete',updated_at=?1 WHERE run_id=?2 AND status='running'",
                    params![now, run_id],
                )
                .map_err(|_| "parallel_run_write_failed")?;
                sequence += 1;
                let terminal = json!({"schema_version":1,"run_id":run_id,"sequence":sequence,"event_type":"run_terminal","timestamp_unix_seconds":now,"metadata":{"status":"complete","final_task_id":task_id}});
                let serialized = serde_json::to_string(&terminal).map_err(|_| "invalid_request")?;
                tx.execute(
                    "INSERT INTO parallel_video_events (run_id,sequence,event_type,event,created_at) VALUES (?1,?2,'run_terminal',?3,?4)",
                    params![run_id, sequence, serialized, now],
                )
                .map_err(|error| database_error("parallel_event_write_failed", error))?;
                run_status_after = "complete";
            } else {
                tx.execute(
                    "UPDATE parallel_video_runs SET updated_at=?1 WHERE run_id=?2",
                    params![now, run_id],
                )
                .map_err(|_| "parallel_run_write_failed")?;
            }
            tx.commit().map_err(|_| "parallel_task_write_failed")?;
            Ok(
                json!({"ok":true,"status":status,"run_status":run_status_after,"event_sequence":sequence}),
            )
        }
        _ => Err("unsupported_storage_operation".to_owned()),
    }
}

fn required_skill_for_tool(tool_name: &str) -> Option<&'static str> {
    match tool_name {
        "web_search" | "web_fetch" | "web_request" | "install_web_skill" => Some("internet_read"),
        "create_image" => Some("image_generate"),
        "create_audio_file" => Some("audio_create"),
        "create_lipsync_video" => Some("video_lipsync"),
        _ => None,
    }
}

pub(crate) fn memory_operation(operation: &str, payload: &Value) -> Result<Value, String> {
    let mode_guard = STORAGE_MODE_LOCK.get_or_init(|| RwLock::new(()));
    if operation == "initialize" {
        let _mode_guard = mode_guard
            .write()
            .map_err(|_| "storage_transition_unavailable".to_owned())?;
        memory_operation_with_mode_lock(operation, payload)
    } else {
        let _mode_guard = mode_guard
            .read()
            .map_err(|_| "storage_transition_unavailable".to_owned())?;
        memory_operation_with_mode_lock(operation, payload)
    }
}

fn memory_operation_with_mode_lock(operation: &str, payload: &Value) -> Result<Value, String> {
    let protection = configured_protection()?.ok_or("storage_mode_choice_required")?;
    let data_root = data_root()?;
    let plaintext = data_root.join("memory.sqlite");
    let encrypted = data_root.join("secure/memory.sqlite");
    let recovery = data_root.join("backups/step7/memory.sqlite");
    if operation == "initialize"
        && protection == StorageProtection::Encrypted
        && has_sqlite_artifacts(&plaintext)
    {
        migrate_plaintext_database(&plaintext, &encrypted, &recovery, Database::Memory)?;
    }
    if operation == "initialize" && protection == StorageProtection::Encrypted {
        migrate_memory_backups(&data_root)?;
    }
    let db = open_encrypted(&encrypted, Database::Memory)?;
    ensure_memory_schema(&db, payload)?;
    if operation == "initialize" || operation == "web_permissions" {
        migrate_legacy_web_approvals(&db)?;
    }
    match operation {
        "initialize" => Ok(json!({"ok":true})),
        "web_search_credentials" => {
            let provider = required_string(payload, "provider", 16)?;
            let account = match provider {
                "google" => "web-search-google-custom-search",
                "brave" => "web-search-brave",
                _ => return Err("unsupported_search_provider".to_owned()),
            };
            let clear = payload
                .get("clear")
                .and_then(Value::as_bool)
                .unwrap_or(false);
            if clear {
                delete_secure_credential(account)?;
                return Ok(json!({"ok":true,"configured":false}));
            }
            if let Some(key) = payload.get("key").and_then(Value::as_str) {
                if key.trim().is_empty() || key.len() > 512 || key.chars().any(char::is_control) {
                    return Err("invalid_search_credential".to_owned());
                }
                write_secure_credential(account, key.trim())?;
                return Ok(json!({"ok":true,"configured":true}));
            }
            let value = read_secure_credential(account)?;
            Ok(json!({"ok":true,"configured":value.is_some(),"key":value}))
        }
        "web_permissions" => {
            let mut permissions = serde_json::Map::new();
            for (key, _label) in WEB_ACCESS_PERMISSIONS {
                let enabled: i64 = db
                    .query_row(
                        "SELECT enabled FROM approvals WHERE approval_key=?1",
                        [key],
                        |row| row.get(0),
                    )
                    .optional()
                    .map_err(|_| "memory_read_failed")?
                    .unwrap_or(0);
                permissions.insert(key.to_string(), json!(enabled != 0));
            }
            Ok(json!({"ok":true,"permissions":permissions}))
        }
        "set_web_permission" => {
            let key = required_string(payload, "permission", 128)?;
            let Some((_, label)) = WEB_ACCESS_PERMISSIONS
                .iter()
                .find(|(known, _)| *known == key)
            else {
                return Err("unsupported_web_permission".to_owned());
            };
            let enabled = payload
                .get("enabled")
                .and_then(Value::as_bool)
                .ok_or("invalid_request")?;
            let now = SystemTime::now()
                .duration_since(UNIX_EPOCH)
                .unwrap_or_default()
                .as_secs_f64();
            db.execute(
                "INSERT INTO approvals(approval_key,label,enabled,created_at,updated_at) VALUES(?1,?2,?3,?4,?4) ON CONFLICT(approval_key) DO UPDATE SET label=excluded.label,enabled=excluded.enabled,updated_at=excluded.updated_at",
                params![key, label, enabled as i64, now],
            ).map_err(|_| "memory_write_failed")?;
            Ok(json!({"ok":true,"permission":key,"enabled":enabled,"label":label}))
        }
        "authorize_web_request" => authorize_web_request(&db, payload),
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
            if key.starts_with("internet.search:")
                || key.starts_with("internet.fetch:")
                || key.starts_with("skill.download:")
            {
                return Err("per_url_approval_disabled".to_owned());
            }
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
        "tool_required_skill" => {
            let tool_name = required_string(payload, "tool_name", 128)?;
            Ok(json!({"ok":true,"required_skill":required_skill_for_tool(&tool_name)}))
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
        "change_admin_password" => {
            let current = payload
                .get("current_password")
                .and_then(Value::as_str)
                .ok_or("invalid_request")?;
            let next = payload
                .get("new_password")
                .and_then(Value::as_str)
                .ok_or("invalid_request")?;
            if next.len() < 8 || next.len() > 256 {
                return Err("admin_password_invalid_length".to_owned());
            }
            let row: Option<(String, String, i64)> = db
                .query_row(
                    "SELECT password_salt,password_hash,iterations FROM tara_admin WHERE id=1",
                    [],
                    |row| Ok((row.get(0)?, row.get(1)?, row.get(2)?)),
                )
                .optional()
                .map_err(|_| "memory_read_failed")?;
            let (salt, hash, iterations) = row.ok_or("admin_not_configured")?;
            if !verify_password(current, &salt, &hash, iterations) {
                return Err("admin_password_incorrect".to_owned());
            }
            let (new_salt, new_hash, new_iterations) = password_record(next)?;
            db.execute(
                "UPDATE tara_admin SET password_salt=?1,password_hash=?2,iterations=?3 WHERE id=1",
                params![new_salt, new_hash, new_iterations],
            )
            .map_err(|_| "memory_write_failed")?;
            Ok(json!({"ok":true}))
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
            let stored: Option<(String, String, f64, String, String)> = db
                .query_row(
                    "SELECT id,title,updated_at,kind,user_id FROM conversations WHERE id=?1",
                    [id],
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
                .map_err(|_| "conversation_read_failed")?;
            let Some((stored_id, stored_title, updated_at, stored_kind, owner)) = stored else {
                return Err("conversation_write_not_visible".to_owned());
            };
            if owner != user {
                return Err("conversation_owner_mismatch".to_owned());
            }
            Ok(
                json!({"ok":true,"conversation":{"id":stored_id,"title":stored_title,"updated_at":updated_at,"message_count":0,"kind":stored_kind}}),
            )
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
            let binned_ids = payload_binned_ids(payload);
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
                .filter(|(id, _)| Some(id.as_str()) != exclude && !binned_ids.contains(id))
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
                .or_else(|| {
                    payload
                        .get("episode_id")
                        .and_then(Value::as_u64)
                        .and_then(|value| i64::try_from(value).ok())
                })
                .or_else(|| {
                    payload
                        .get("episode_id")
                        .and_then(Value::as_str)
                        .and_then(|value| value.parse::<i64>().ok())
                })
                .filter(|value| *value > 0)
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
            let conflict = find_title_conflict(&db, user, title_key, id, &payload_binned_ids(payload))?;
            if let Some((existing_id, existing_title, existing_kind)) = conflict {
                return Ok(
                    json!({"ok":false,"code":"title_conflict","existing_id":existing_id,"existing_title":existing_title,"existing_kind":existing_kind}),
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
                (Some(id), true) => ("SELECT user_text,actions,outcome FROM episodes WHERE user_id=?1 AND conversation_id=?2 ORDER BY id DESC LIMIT 200", vec![user.to_owned(),id.to_owned()]),
                (Some(id), false) => ("SELECT user_text,actions,outcome FROM episodes WHERE user_id=?1 AND conversation_id=?2 ORDER BY id DESC LIMIT ?3", vec![user.to_owned(),id.to_owned(),limit.to_string()]),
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

const WEB_ACCESS_PERMISSIONS: [(&str, &str); 3] = [
    (
        "web_access.public_get",
        "Public HTTP and HTTPS websites · GET only",
    ),
    (
        "web_access.public_all_methods",
        "Public HTTP and HTTPS websites · All standard methods",
    ),
    (
        "web_access.private_all_methods",
        "Public and local/private apps · All standard methods",
    ),
];

fn migrate_legacy_web_approvals(db: &Connection) -> Result<(), String> {
    db.execute_batch("CREATE TABLE IF NOT EXISTS tara_storage_migrations(migration_id TEXT PRIMARY KEY,applied_at REAL NOT NULL);")
        .map_err(|_| "memory_database_schema_failed")?;
    let applied_v1: bool = db.query_row(
        "SELECT EXISTS(SELECT 1 FROM tara_storage_migrations WHERE migration_id='web-protocol-permissions-v1')",
        [], |row| row.get(0),
    ).map_err(|_| "memory_read_failed")?;
    let applied_v2: bool = db.query_row(
        "SELECT EXISTS(SELECT 1 FROM tara_storage_migrations WHERE migration_id='web-protocol-permissions-v2')",
        [], |row| row.get(0),
    ).map_err(|_| "memory_read_failed")?;
    if applied_v1 && applied_v2 {
        return Ok(());
    }
    let now = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default()
        .as_secs_f64();
    db.execute_batch("BEGIN IMMEDIATE")
        .map_err(|_| "memory_write_failed")?;
    let result = (|| {
        if !applied_v1 {
            // Discard URL/query approvals and replace them with protocol grants.
            db.execute("DELETE FROM approvals WHERE approval_key LIKE 'internet.search:%' OR approval_key LIKE 'internet.fetch:%' OR approval_key LIKE 'skill.download:%'", []).map_err(|_| "memory_write_failed")?;
            for (key, label) in WEB_ACCESS_PERMISSIONS {
                db.execute("INSERT OR IGNORE INTO approvals(approval_key,label,enabled,created_at,updated_at) VALUES(?1,?2,0,?3,?3)", params![key,label,now]).map_err(|_| "memory_write_failed")?;
            }
            db.execute("INSERT INTO tara_storage_migrations(migration_id,applied_at) VALUES('web-protocol-permissions-v1',?1)", [now]).map_err(|_| "memory_write_failed")?;
        }
        if !applied_v2 {
            let previous_enabled: i64 = db.query_row("SELECT COALESCE(MAX(enabled),0) FROM approvals WHERE approval_key IN ('web_access.public_http_get','web_access.public_https_get','web_access.public_get')", [], |row| row.get(0)).map_err(|_| "memory_read_failed")?;
            db.execute("INSERT INTO approvals(approval_key,label,enabled,created_at,updated_at) VALUES(?1,?2,?3,?4,?4) ON CONFLICT(approval_key) DO UPDATE SET label=excluded.label,enabled=MAX(approvals.enabled,excluded.enabled),updated_at=excluded.updated_at", params!["web_access.public_get", "Public HTTP and HTTPS websites · GET only", previous_enabled, now]).map_err(|_| "memory_write_failed")?;
            db.execute("DELETE FROM approvals WHERE approval_key IN ('web_access.public_http_get','web_access.public_https_get')", []).map_err(|_| "memory_write_failed")?;
            for (key, label) in WEB_ACCESS_PERMISSIONS {
                db.execute(
                    "UPDATE approvals SET label=?1 WHERE approval_key=?2",
                    params![label, key],
                )
                .map_err(|_| "memory_write_failed")?;
            }
            db.execute("INSERT INTO tara_storage_migrations(migration_id,applied_at) VALUES('web-protocol-permissions-v2',?1)", [now]).map_err(|_| "memory_write_failed")?;
        }
        Ok::<(), String>(())
    })();
    match result {
        Ok(()) => db
            .execute_batch("COMMIT")
            .map_err(|_| "memory_write_failed".to_owned()),
        Err(error) => {
            let _ = db.execute_batch("ROLLBACK");
            Err(error)
        }
    }
}

fn authorize_web_request(db: &Connection, payload: &Value) -> Result<Value, String> {
    let permission = required_string(payload, "permission", 128)?;
    let scheme = required_string(payload, "scheme", 8)?.to_ascii_lowercase();
    let method = required_string(payload, "method", 16)?.to_ascii_uppercase();
    let private_host = payload
        .get("private_host")
        .and_then(Value::as_bool)
        .ok_or("invalid_request")?;
    let supported_method = matches!(
        method.as_str(),
        "GET" | "HEAD" | "OPTIONS" | "POST" | "PUT" | "PATCH" | "DELETE"
    );
    let expected = if private_host {
        "web_access.private_all_methods"
    } else if method == "GET" {
        "web_access.public_get"
    } else {
        "web_access.public_all_methods"
    };
    if !matches!(scheme.as_str(), "http" | "https") || !supported_method || permission != expected {
        return Err("invalid_request".to_owned());
    }
    let grants = if private_host {
        vec!["web_access.private_all_methods"]
    } else if method == "GET" {
        vec![
            expected,
            "web_access.public_all_methods",
            "web_access.private_all_methods",
        ]
    } else {
        vec![expected, "web_access.private_all_methods"]
    };
    let mut enabled = false;
    for grant in grants {
        enabled |= db
            .query_row(
                "SELECT enabled FROM approvals WHERE approval_key=?1",
                [grant],
                |row| row.get::<_, i64>(0),
            )
            .optional()
            .map_err(|_| "memory_read_failed")?
            .unwrap_or(0)
            != 0;
    }
    if !enabled {
        return Err("web_permission_disabled".to_owned());
    }
    Ok(json!({"ok":true,"permission":permission,"method":method}))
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

/// Binned conversation ids sent by the frontend, which owns the Bin
/// (localStorage). Binned projects never block title reuse and several of
/// them may share one name; each keeps its unique id.
fn payload_binned_ids(payload: &Value) -> std::collections::HashSet<String> {
    payload
        .get("binned_ids")
        .and_then(Value::as_array)
        .map(|items| {
            items
                .iter()
                .filter_map(Value::as_str)
                .map(|item| item.trim().chars().take(80).collect::<String>())
                .filter(|item| !item.is_empty())
                .take(1000)
                .collect()
        })
        .unwrap_or_default()
}

/// The non-binned conversation, if any, already using `title_key`.
fn find_title_conflict(
    db: &Connection,
    user: &str,
    title_key: &str,
    exclude_id: &str,
    binned_ids: &std::collections::HashSet<String>,
) -> Result<Option<(String, String, String)>, String> {
    let mut statement = db
        .prepare("SELECT id,title,kind FROM conversations WHERE user_id=?1 AND title_key=?2 AND id<>?3")
        .map_err(|_| "memory_read_failed")?;
    let rows = statement
        .query_map(params![user, title_key, exclude_id], |row| {
            Ok((
                row.get::<_, String>(0)?,
                row.get::<_, String>(1)?,
                row.get::<_, String>(2)?,
            ))
        })
        .map_err(|_| "memory_read_failed")?
        .collect::<Result<Vec<_>, _>>()
        .map_err(|_| "memory_read_failed")?;
    Ok(rows
        .into_iter()
        .find(|(existing_id, _, _)| !binned_ids.contains(existing_id)))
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
    // Empty video conversations are valid drafts and must survive subsequent
    // conversation-list reads; only discard empty chat shells.
    db.execute("DELETE FROM conversations WHERE kind<>'video' AND NOT EXISTS (SELECT 1 FROM episodes e WHERE e.conversation_id=conversations.id)",[]).map_err(|_|"memory_database_schema_failed")?;
    db.execute(
        "UPDATE conversations SET title_key=lower(trim(title)) WHERE title_key=''",
        [],
    )
    .map_err(|_| "memory_database_schema_failed")?;
    // Title uniqueness applies only outside the Bin (see payload_binned_ids),
    // which a database-wide unique index cannot express. Drop the legacy
    // index; rename/create enforce uniqueness in code, excluding binned ids.
    let _ = db.execute_batch("DROP INDEX IF EXISTS conversations_user_title_unique");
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
        .ok_or("invalid_profile_languages")?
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
        let was_pending = prior.2 == PENDING_EPISODE_OUTCOME;
        let mut versions: Vec<Value> =
            serde_json::from_str(&prior.5).map_err(|_| "memory_row_corrupt")?;
        let previous = json!({"user":prior.0,"actions":serde_json::from_str::<Value>(&prior.1).map_err(|_|"memory_row_corrupt")?,"assistant":prior.2,"created_at":prior.3,"duration_seconds":prior.4});
        if !was_pending && versions.last() != Some(&previous) {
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
    let title = required_string(payload, "title", 480)?.to_owned();
    if title.chars().count() > 120 {
        return Err("invalid_request".into());
    }
    let mode = required_string(payload, "mode", 16)?.to_owned();
    let prompt = required_multiline_text(payload, "prompt", 80_000)?.to_owned();
    if prompt.chars().count() > 20_000 {
        return Err("invalid_request".into());
    }
    let aspect_ratio = required_string(payload, "aspect_ratio", 8)?.to_owned();
    let max_duration = if aspect_ratio == "9:16" { 60.0 } else { 600.0 };
    let target_duration = payload
        .get("target_duration")
        .and_then(Value::as_f64)
        .filter(|value| (1.0..=max_duration).contains(value))
        .ok_or("invalid_request")?;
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

fn required_multiline_text<'a>(
    payload: &'a Value,
    key: &str,
    max_len: usize,
) -> Result<&'a str, String> {
    let value = payload
        .get(key)
        .and_then(Value::as_str)
        .ok_or("invalid_request")?;
    if value.is_empty()
        || value.len() > max_len
        || value
            .chars()
            .any(|character| character.is_control() && !matches!(character, '\n' | '\r' | '\t'))
    {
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

fn hash_media_file(data_root: &Path, file_name: &str) -> Result<String, String> {
    if !safe_media_filename(file_name) {
        return Err("media_not_found".to_owned());
    }
    let media_root = data_root.join("media-library/files");
    let root = fs::canonicalize(&media_root).map_err(|_| "media_not_found")?;
    let path = fs::canonicalize(media_root.join(file_name)).map_err(|_| "media_not_found")?;
    if !path.starts_with(&root) {
        return Err("media_not_found".to_owned());
    }
    let mut file = fs::File::open(path).map_err(|_| "media_not_found")?;
    let mut hasher = Sha256::new();
    let mut buffer = [0_u8; 64 * 1024];
    loop {
        let read = file.read(&mut buffer).map_err(|_| "media_read_failed")?;
        if read == 0 {
            break;
        }
        hasher.update(&buffer[..read]);
    }
    Ok(format!("sha256:{:x}", hasher.finalize()))
}

fn media_row(db: &Connection, id: &str) -> Result<Option<Value>, String> {
    db.query_row(
        "SELECT id,kind,source,filename,mime_type,file_name,thumbnail_name,width,height,aspect_ratio,created_at,deleted_at,content_hash FROM media WHERE id=?1",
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
    let content_hash = row.get::<_, String>(12)?;
    if !valid_media_token(&id)
        || !matches!(kind.as_str(), "image" | "video")
        || !matches!(source.as_str(), "uploaded" | "generated")
        || !safe_media_filename(&filename)
        || !safe_media_filename(&file_name)
        || (!content_hash.is_empty()
            && (!content_hash.starts_with("sha256:")
                || content_hash.len() != 71
                || !content_hash[7..]
                    .bytes()
                    .all(|byte| byte.is_ascii_hexdigit())))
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
        "deleted_at": row.get::<_, Option<f64>>(11)?,
        "content_hash": content_hash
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
pub(crate) fn open_encrypted(_path: &Path, database: Database) -> Result<Connection, String> {
    #[cfg(test)]
    let (actual_path, protection) = if matches!(database, Database::MigrationTest) {
        (_path.to_path_buf(), StorageProtection::Encrypted)
    } else {
        active_database_path(database)?
    };
    #[cfg(not(test))]
    let (actual_path, protection) = active_database_path(database)?;

    #[cfg(not(test))]
    if protection == StorageProtection::Encrypted {
        let root = data_root()?;
        let (plain_path, _, recovery) = database_paths(&root, database)?;
        if has_sqlite_artifacts(&plain_path) {
            migrate_plaintext_database(&plain_path, &actual_path, &recovery, database)?;
        }
    }

    if let Some(parent) = actual_path.parent() {
        fs::create_dir_all(parent).map_err(|_| "database_directory_unavailable".to_owned())?;
        set_private_directory(parent)?;
    }

    let key = if protection == StorageProtection::Encrypted {
        Some(database_key(database, !actual_path.exists())?)
    } else {
        None
    };
    let connection =
        Connection::open(&actual_path).map_err(|_| "database_open_failed".to_owned())?;
    if let Some(key) = key {
        connection
            .execute_batch(&format!("PRAGMA key = \"x'{key}'\";"))
            .map_err(|_| "database_key_rejected".to_owned())?;
    }
    verify_database_readable(&connection, protection == StorageProtection::Encrypted)?;
    connection
        .execute_batch(
            "PRAGMA cipher_memory_security = ON;
             PRAGMA foreign_keys = ON;
             PRAGMA secure_delete = ON;
             PRAGMA temp_store = MEMORY;
             PRAGMA journal_mode = WAL;",
        )
        .map_err(|_| "database_configuration_failed".to_owned())?;
    set_private_file(&actual_path)?;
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
    fn web_permission_migration_and_rust_authorization_enforce_scope_and_method() {
        let db = Connection::open_in_memory().unwrap();
        db.execute_batch("CREATE TABLE approvals(approval_key TEXT PRIMARY KEY,label TEXT NOT NULL,enabled INTEGER NOT NULL,created_at REAL NOT NULL,updated_at REAL NOT NULL);").unwrap();
        db.execute("INSERT INTO approvals VALUES('internet.fetch:abc','Read public URL: secret.example',1,1,1)", []).unwrap();
        db.execute(
            "INSERT INTO approvals VALUES('web_access.public_http_get','Old HTTP GET',0,1,1)",
            [],
        )
        .unwrap();
        db.execute(
            "INSERT INTO approvals VALUES('web_access.public_https_get','Old HTTPS GET',1,1,1)",
            [],
        )
        .unwrap();
        db.execute(
            "INSERT INTO approvals VALUES('other.permission','Preserved action',1,1,1)",
            [],
        )
        .unwrap();
        migrate_legacy_web_approvals(&db).unwrap();
        let old_count: i64 = db
            .query_row(
                "SELECT count(*) FROM approvals WHERE approval_key LIKE 'internet.%'",
                [],
                |row| row.get(0),
            )
            .unwrap();
        assert_eq!(old_count, 0);
        let kept: i64 = db
            .query_row(
                "SELECT count(*) FROM approvals WHERE approval_key='other.permission'",
                [],
                |row| row.get(0),
            )
            .unwrap();
        assert_eq!(kept, 1);

        let http_get = json!({"permission":"web_access.public_get","scheme":"http","method":"GET","private_host":false});
        assert!(authorize_web_request(&db, &http_get).is_ok());
        let https_get = json!({"permission":"web_access.public_get","scheme":"https","method":"GET","private_host":false});
        assert!(authorize_web_request(&db, &https_get).is_ok());
        let post_as_get = json!({"permission":"web_access.public_get","scheme":"https","method":"POST","private_host":false});
        assert_eq!(
            authorize_web_request(&db, &post_as_get).unwrap_err(),
            "invalid_request"
        );
        let post = json!({"permission":"web_access.public_all_methods","scheme":"https","method":"POST","private_host":false});
        assert_eq!(
            authorize_web_request(&db, &post).unwrap_err(),
            "web_permission_disabled"
        );
        let retired: i64 = db.query_row("SELECT count(*) FROM approvals WHERE approval_key IN ('web_access.public_http_get','web_access.public_https_get')", [], |row| row.get(0)).unwrap();
        assert_eq!(retired, 0);
        db.execute(
            "UPDATE approvals SET enabled=1 WHERE approval_key='web_access.private_all_methods'",
            [],
        )
        .unwrap();
        assert!(authorize_web_request(&db, &post).is_ok());
        let local = json!({"permission":"web_access.private_all_methods","scheme":"http","method":"DELETE","private_host":true});
        assert!(authorize_web_request(&db, &local).is_ok());
    }

    #[test]
    fn tool_skill_requirements_are_declared_by_the_rust_policy() {
        assert_eq!(required_skill_for_tool("web_search"), Some("internet_read"));
        assert_eq!(required_skill_for_tool("web_fetch"), Some("internet_read"));
        assert_eq!(
            required_skill_for_tool("web_request"),
            Some("internet_read")
        );
        assert_eq!(
            required_skill_for_tool("install_web_skill"),
            Some("internet_read")
        );
        assert_eq!(
            required_skill_for_tool("create_image"),
            Some("image_generate")
        );
        assert_eq!(
            required_skill_for_tool("create_audio_file"),
            Some("audio_create")
        );
        assert_eq!(
            required_skill_for_tool("create_lipsync_video"),
            Some("video_lipsync")
        );
        assert_eq!(required_skill_for_tool("read_file"), None);
    }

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

    #[test]
    fn binned_titles_do_not_block_reuse_and_bin_may_hold_duplicates() {
        let db = Connection::open_in_memory().unwrap();
        ensure_memory_schema(&db, &json!({})).unwrap();
        // Legacy unique index is gone, so the Bin can hold same-name projects.
        for id in ["binned-1", "binned-2", "active-1"] {
            db.execute(
                "INSERT INTO conversations(id,title,created_at,updated_at,user_id,title_key,kind) VALUES(?1,'Rain',1,1,'default','rain','video')",
                [id],
            )
            .unwrap();
        }
        let binned = payload_binned_ids(&json!({"binned_ids": ["binned-1", "binned-2"]}));
        // Only the non-binned project conflicts; binned ones are ignored.
        let conflict = find_title_conflict(&db, "default", "rain", "renaming", &binned)
            .unwrap()
            .unwrap();
        assert_eq!(conflict.0, "active-1");
        // A title that exists only in the Bin has no conflict.
        db.execute("DELETE FROM conversations WHERE id='active-1'", [])
            .unwrap();
        assert!(find_title_conflict(&db, "default", "rain", "renaming", &binned)
            .unwrap()
            .is_none());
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
