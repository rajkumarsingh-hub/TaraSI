"""What Tara has been taught, and what she has already done."""

from __future__ import annotations

import json
import hashlib
import hmac
import re
import secrets
import sqlite3
import time
import os
from pathlib import Path

from tara.skills import BUILTIN_SKILLS
from tara.storage_lock import acquire_legacy_database_lock, release_legacy_database_lock
from tara.web_access import PERMISSION_LABELS, permission_for_request, permission_covers

TOKEN = re.compile(r"[a-z0-9]+")
PENDING_EPISODE_OUTCOME = "Tara was interrupted before finishing this reply."


class ConversationTitleConflict(ValueError):
    def __init__(self, title: str, existing_id: str):
        super().__init__(f'A conversation named “{title}” already exists.')
        self.title = title
        self.existing_id = existing_id


class Memory:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self.user_id = "default"
        self._rust_storage = os.environ.get("TARA_TAURI_WORKER") == "1"
        if self._rust_storage:
            self._db = None
            self._fts_available = False
            result = self._rust("initialize", {"created_at": time.time(), "built_in_skills": BUILTIN_SKILLS})
            self._fts_available = bool(result.get("fts_available"))
            return
        self._storage_lock = acquire_legacy_database_lock(path)
        self._db = sqlite3.connect(path)
        path.parent.chmod(0o700)
        if path.exists():
            path.chmod(0o600)
        self._db.execute(
            """
            create table if not exists teachings (
                id integer primary key autoincrement,
                text text not null,
                created_at real not null
            )
            """
        )
        self._db.execute(
            """
            create table if not exists episodes (
                id integer primary key autoincrement,
                user_text text not null,
                actions text not null,
                outcome text not null,
                created_at real not null,
                duration_seconds integer not null default 0,
                versions text not null default '[]'
            )
            """
        )
        episode_columns = {row[1] for row in self._db.execute("pragma table_info(episodes)")}
        if "conversation_id" not in episode_columns:
            self._db.execute("alter table episodes add column conversation_id text not null default 'default'")
        if "user_id" not in episode_columns:
            self._db.execute("alter table episodes add column user_id text not null default 'default'")
        if "duration_seconds" not in episode_columns:
            self._db.execute("alter table episodes add column duration_seconds integer not null default 0")
        if "versions" not in episode_columns:
            self._db.execute("alter table episodes add column versions text not null default '[]'")
        teaching_columns = {row[1] for row in self._db.execute("pragma table_info(teachings)")}
        if "user_id" not in teaching_columns:
            self._db.execute("alter table teachings add column user_id text not null default 'default'")
        self._db.execute("""
            create table if not exists conversations (
                id text primary key,
                title text not null,
                created_at real not null,
                updated_at real not null
            )
        """)
        conversation_columns = {row[1] for row in self._db.execute("pragma table_info(conversations)")}
        if "user_id" not in conversation_columns:
            self._db.execute("alter table conversations add column user_id text not null default 'default'")
        if "title_key" not in conversation_columns:
            self._db.execute("alter table conversations add column title_key text not null default ''")
        if "kind" not in conversation_columns:
            self._db.execute("alter table conversations add column kind text not null default 'chat'")
        self._db.execute(
            "insert or ignore into conversations(id,title,created_at,updated_at) "
            "select 'default','Earlier conversation',min(created_at),max(created_at) from episodes having count(*) > 0"
        )
        self._db.execute("delete from conversations where not exists (select 1 from episodes e where e.conversation_id=conversations.id)")
        for conversation_id, title in self._db.execute("select id,title from conversations").fetchall():
            self._db.execute("update conversations set title_key=? where id=?", (self._title_key(title), conversation_id))
        try:
            self._db.execute("create unique index if not exists conversations_user_title_unique on conversations(user_id,title_key)")
        except sqlite3.IntegrityError:
            # Keep old data readable if it predates title uniqueness; all new
            # writes still check collisions while holding an immediate lock.
            pass
        try:
            self._db.execute(
                "create virtual table if not exists memory_search using fts5(kind unindexed, item_id unindexed, searchable)"
            )
            self._fts_available = True
        except sqlite3.OperationalError:
            self._fts_available = False
        if self._fts_available:
            # Backfill old rows once, then index each new memory item as it is saved.
            for kind, table, text_expr in (
                ("teaching", "teachings", "text"),
                ("episode", "episodes", "user_text || ' ' || actions || ' ' || outcome"),
            ):
                for item_id, searchable in self._db.execute(
                    f"select id, {text_expr} from {table} where not exists "
                    "(select 1 from memory_search where kind=? and cast(item_id as integer)=id)", (kind,)
                ).fetchall():
                    self._db.execute(
                        "insert into memory_search(kind,item_id,searchable) values(?,?,?)",
                        (kind, str(item_id), searchable),
                    )
        self._db.execute(
            """
            create table if not exists approvals (
                approval_key text primary key,
                label text not null,
                enabled integer not null,
                created_at real not null,
                updated_at real not null
            )
            """
        )
        self._db.execute(
            """
            create table if not exists skills (
                id text primary key,
                name text not null,
                description text not null,
                instructions text not null,
                source text not null default '',
                enabled integer not null,
                built_in integer not null,
                created_at real not null
            )
            """
        )
        self._db.execute(
            """
            create table if not exists voice_profiles (
                id text primary key,
                name text not null,
                profile_type text not null,
                source text not null,
                engine_voice text not null default '',
                embedding text not null default '',
                protected integer not null default 0,
                created_at real not null,
                updated_at real not null
            )
            """
        )
        self._db.execute(
            """
            create table if not exists voice_enrollment (
                id integer primary key check (id=1),
                embeddings text not null,
                updated_at real not null
            )
            """
        )
        self._db.executescript(
            """
            create table if not exists speaker_people (
                id text primary key,
                name text not null,
                active_language text not null default 'en',
                is_primary integer not null default 0,
                created_at real not null
            );
            create table if not exists speaker_embeddings (
                id integer primary key autoincrement,
                profile_id text not null references speaker_people(id) on delete cascade,
                language text not null,
                sample_index integer not null,
                embedding text not null,
                model_sha256 text not null,
                created_at real not null,
                unique(profile_id, language, sample_index)
            );
            create table if not exists speaker_enrollment_sessions (
                profile_id text not null references speaker_people(id) on delete cascade,
                language text not null,
                embeddings text not null,
                updated_at real not null,
                primary key(profile_id, language)
            );
            create table if not exists tara_admin (
                id integer primary key check(id=1),
                profile_id text not null references speaker_people(id),
                password_salt text not null,
                password_hash text not null,
                iterations integer not null,
                created_at real not null
            );
            """
        )
        now = time.time()
        self._db.execute(
            """insert or ignore into voice_profiles
               (id,name,profile_type,source,embedding,protected,created_at,updated_at)
               values ('user_primary','Your voice','speaker','local enrollment','',1,?,?)""",
            (now, now),
        )
        now = time.time()
        for skill in BUILTIN_SKILLS:
            self._db.execute(
                """insert into skills
                (id, name, description, instructions, source, enabled, built_in, created_at)
                values (?, ?, ?, ?, '', ?, 1, ?)
                on conflict(id) do update set name=excluded.name,
                    description=excluded.description, instructions=excluded.instructions""",
                (skill["id"], skill["name"], skill["description"], skill["instructions"], int(skill["enabled"]), now),
            )
        self._migrate_web_access_permissions()
        self._db.commit()

    def _migrate_web_access_permissions(self) -> None:
        self._db.execute("CREATE TABLE IF NOT EXISTS tara_storage_migrations(migration_id TEXT PRIMARY KEY, applied_at REAL NOT NULL)")
        now = time.time()
        applied_v1 = self._db.execute("SELECT 1 FROM tara_storage_migrations WHERE migration_id='web-protocol-permissions-v1'").fetchone()
        if not applied_v1:
            self._db.execute("DELETE FROM approvals WHERE approval_key LIKE 'internet.search:%' OR approval_key LIKE 'internet.fetch:%' OR approval_key LIKE 'skill.download:%'")
            for key, label in PERMISSION_LABELS.items():
                self._db.execute("INSERT OR IGNORE INTO approvals(approval_key,label,enabled,created_at,updated_at) VALUES(?,?,0,?,?)", (key, label, now, now))
            self._db.execute("INSERT INTO tara_storage_migrations(migration_id,applied_at) VALUES('web-protocol-permissions-v1',?)", (now,))
        applied_v2 = self._db.execute("SELECT 1 FROM tara_storage_migrations WHERE migration_id='web-protocol-permissions-v2'").fetchone()
        if not applied_v2:
            legacy = self._db.execute("SELECT approval_key,enabled FROM approvals WHERE approval_key IN ('web_access.public_http_get','web_access.public_https_get','web_access.public_get')").fetchall()
            enabled = int(any(bool(value) for _key, value in legacy))
            self._db.execute("INSERT INTO approvals(approval_key,label,enabled,created_at,updated_at) VALUES(?,?,?, ?,?) ON CONFLICT(approval_key) DO UPDATE SET label=excluded.label,enabled=max(approvals.enabled,excluded.enabled),updated_at=excluded.updated_at", ("web_access.public_get", PERMISSION_LABELS["web_access.public_get"], enabled, now, now))
            self._db.execute("DELETE FROM approvals WHERE approval_key IN ('web_access.public_http_get','web_access.public_https_get')")
            for key, label in PERMISSION_LABELS.items():
                self._db.execute("UPDATE approvals SET label=? WHERE approval_key=?", (label, key))
            self._db.execute("INSERT INTO tara_storage_migrations(migration_id,applied_at) VALUES('web-protocol-permissions-v2',?)", (now,))

    @staticmethod
    def _rust_raw(operation: str, payload: dict) -> dict:
        from tara.broker_client import request_storage_operation
        return request_storage_operation("memory", operation, payload)

    @staticmethod
    def _rust(operation: str, payload: dict) -> dict:
        result = Memory._rust_raw(operation, payload)
        if not isinstance(result, dict) or result.get("ok") is not True:
            message = result.get("message") if isinstance(result, dict) else None
            code = result.get("code") if isinstance(result, dict) else None
            diagnostic = f" (storage error: {code})" if isinstance(code, str) and re.fullmatch(r"[a-z0-9_]{1,64}", code) else ""
            raise ValueError((message or "The secure memory store is unavailable.") + diagnostic)
        return result

    def close(self) -> None:
        if self._rust_storage:
            return
        self._db.close()
        release_legacy_database_lock(getattr(self, "_storage_lock", None))

    @staticmethod
    def _title_key(title: str) -> str:
        return " ".join(title.split()).casefold()

    def _available_title(self, title: str, user_id: str, exclude_id: str | None = None) -> str:
        if self._rust_storage:
            return str(self._rust("available_title", {"title": title, "user_id": user_id, "exclude_id": exclude_id})["title"])
        base = " ".join(title.split())[:80] or "New Chat"
        rows = self._db.execute("select id,title_key from conversations where user_id=?", (user_id,)).fetchall()
        used = {key for conversation_id, key in rows if conversation_id != exclude_id}
        candidate = base
        suffix_number = 2
        while self._title_key(candidate) in used:
            suffix = f" ({suffix_number})"
            candidate = base[:80-len(suffix)] + suffix
            suffix_number += 1
        return candidate

    def move_default_user_data(self, user_id: str) -> None:
        """Associate pre-profile local data with the machine's default user."""
        if not user_id or user_id == "default":
            return
        if self._rust_storage:
            self._rust("move_default_user_data", {"user_id": user_id})
            return
        self._db.execute("update teachings set user_id=? where user_id='default'", (user_id,))
        self._db.execute("update episodes set user_id=? where user_id='default'", (user_id,))
        self._db.execute("update conversations set user_id=? where user_id='default'", (user_id,))
        self._db.commit()

    def remember(self, text: str, user_id: str | None = None) -> int:
        cleaned = " ".join(text.split())
        if not cleaned:
            raise ValueError("Nothing to remember.")
        if self._rust_storage:
            return int(self._rust("remember", {"text": cleaned, "user_id": user_id or self.user_id, "created_at": time.time()})["id"])
        cur = self._db.execute(
            "insert into teachings (text, created_at, user_id) values (?, ?, ?)",
            (cleaned, time.time(), user_id or self.user_id),
        )
        if self._fts_available:
            self._db.execute("insert into memory_search values('teaching',?,?)", (str(cur.lastrowid), cleaned))
        self._db.commit()
        return int(cur.lastrowid)

    def teaching_entries(self, limit: int = 200, user_id: str | None = None) -> list[dict]:
        if self._rust_storage:
            return self._rust("teaching_entries", {"limit": limit, "user_id": user_id or self.user_id}).get("items", [])
        rows = self._db.execute(
            "select id,text from teachings where user_id=? order by id",
            (user_id or self.user_id,),
        ).fetchall()
        return [{"id": int(row[0]), "text": str(row[1])} for row in rows[-limit:]]

    def update_teaching(self, teaching_id: int, text: str, user_id: str | None = None) -> bool:
        owner = user_id or self.user_id
        cleaned = " ".join(text.split())
        if not cleaned:
            raise ValueError("A remembered fact cannot be empty.")
        if self._rust_storage:
            return bool(self._rust("update_teaching", {"id": teaching_id, "text": cleaned, "user_id": owner}).get("changed"))
        self._db.execute("begin immediate")
        try:
            found = self._db.execute(
                "select 1 from teachings where id=? and user_id=?", (teaching_id, owner)
            ).fetchone()
            if not found:
                self._db.rollback()
                return False
            if self._fts_available:
                self._db.execute("delete from memory_search where kind='teaching' and item_id=?", (str(teaching_id),))
            self._db.execute("update teachings set text=? where id=? and user_id=?", (cleaned, teaching_id, owner))
            if self._fts_available:
                self._db.execute("insert into memory_search values('teaching',?,?)", (str(teaching_id), cleaned))
            self._db.commit()
            return True
        except Exception:
            self._db.rollback()
            raise

    def delete_teaching(self, teaching_id: int, user_id: str | None = None) -> bool:
        owner = user_id or self.user_id
        if self._rust_storage:
            return bool(self._rust("delete_teaching", {"id": teaching_id, "user_id": owner}).get("changed"))
        self._db.execute("begin immediate")
        try:
            found = self._db.execute(
                "select 1 from teachings where id=? and user_id=?", (teaching_id, owner)
            ).fetchone()
            if not found:
                self._db.rollback()
                return False
            if self._fts_available:
                self._db.execute("delete from memory_search where kind='teaching' and item_id=?", (str(teaching_id),))
            self._db.execute("delete from teachings where id=? and user_id=?", (teaching_id, owner))
            self._db.commit()
            return True
        except Exception:
            self._db.rollback()
            raise

    def recent_action_entries(self, limit: int | None = None, user_id: str | None = None) -> list[dict]:
        if self._rust_storage:
            return self._rust("recent_action_entries", {"limit": limit, "user_id": user_id or self.user_id}).get("items", [])
        query = "select id,user_text,actions,outcome from episodes where user_id=? and actions!='[]' order by id desc"
        params: tuple = (user_id or self.user_id,)
        if limit is not None:
            query += " limit ?"
            params = (*params, limit)
        rows = self._db.execute(query, params).fetchall()
        return [
            {"id": int(row[0]), "user_text": str(row[1]), "actions": json.loads(row[2]), "outcome": str(row[3])}
            for row in reversed(rows)
        ]

    def delete_recent_action(self, episode_id: int, user_id: str | None = None) -> bool:
        owner = user_id or self.user_id
        if self._rust_storage:
            return bool(self._rust("delete_recent_action", {"episode_id": episode_id, "user_id": owner}).get("changed"))
        self._db.execute("begin immediate")
        try:
            row = self._db.execute(
                "select user_text,outcome from episodes where id=? and user_id=? and actions!='[]'",
                (episode_id, owner),
            ).fetchone()
            if not row:
                self._db.rollback()
                return False
            if self._fts_available:
                self._db.execute("delete from memory_search where kind='episode' and item_id=?", (str(episode_id),))
            self._db.execute("update episodes set actions='[]' where id=? and user_id=?", (episode_id, owner))
            if self._fts_available:
                self._db.execute("insert into memory_search values('episode',?,?)", (str(episode_id), f"{row[0]} {row[1]}"))
            self._db.commit()
            return True
        except Exception:
            self._db.rollback()
            raise

    def approvals(self) -> list[dict]:
        if self._rust_storage:
            return self._rust("approvals", {}).get("items", [])
        rows = self._db.execute(
            "select approval_key, label, enabled, created_at, updated_at from approvals order by created_at desc"
        ).fetchall()
        return [
            {"key": key, "label": label, "enabled": bool(enabled), "created_at": created, "updated_at": updated}
            for key, label, enabled, created, updated in rows
        ]

    def web_permissions(self) -> dict[str, bool]:
        if self._rust_storage:
            return self._rust("web_permissions", {}).get("permissions", {})
        rows = self._db.execute("select approval_key,enabled from approvals where approval_key like 'web_access.%'").fetchall()
        values = {key: bool(enabled) for key, enabled in rows}
        return {key: values.get(key, False) for key in PERMISSION_LABELS}

    def set_web_permission(self, key: str, enabled: bool) -> None:
        if key not in PERMISSION_LABELS:
            raise ValueError("Choose one of Tara's defined web access permissions.")
        if self._rust_storage:
            self._rust("set_web_permission", {"permission": key, "enabled": bool(enabled)})
            return
        self._db.execute("update approvals set enabled=?,updated_at=? where approval_key=?", (int(bool(enabled)), time.time(), key))
        self._db.commit()

    def web_search_credentials(self, provider: str, *, key: str | None = None, clear: bool = False) -> dict:
        if provider not in {"google", "brave"}:
            raise ValueError("Choose Google or Brave Search.")
        if not self._rust_storage:
            raise RuntimeError("Secure web search credentials require the Tara desktop app.")
        payload = {"provider": provider, "clear": clear}
        if key is not None:
            payload["key"] = key
        return self._rust("web_search_credentials", payload)

    def authorize_web_request(self, url: str, method: str, *, private_host: bool) -> str:
        key = permission_for_request(url, method, private_host=private_host)
        if key is None:
            raise ValueError("Only HTTP or HTTPS with a supported standard method is allowed.")
        if self._rust_storage:
            result = self._rust("authorize_web_request", {"permission": key, "scheme": url.split(":", 1)[0].lower(), "method": method.upper(), "private_host": bool(private_host)})
            return str(result.get("permission") or key)
        enabled = self.web_permissions()
        if not any(value and permission_covers(grant, url.split(":", 1)[0], method, private_host=private_host) for grant, value in enabled.items()):
            raise ValueError("Tara does not have an enabled permission for this website or app request.")
        return key

    def approval_enabled(self, approval_key: str) -> bool:
        if self._rust_storage:
            return bool(self._rust("approval_enabled", {"approval_key": approval_key}).get("value"))
        row = self._db.execute(
            "select enabled from approvals where approval_key=?", (approval_key,)
        ).fetchone()
        return bool(row and row[0])

    def approval_exists(self, approval_key: str) -> bool:
        if self._rust_storage:
            return bool(self._rust("approval_exists", {"approval_key": approval_key}).get("value"))
        return self._db.execute(
            "select 1 from approvals where approval_key=?", (approval_key,)
        ).fetchone() is not None

    def set_approval(self, approval_key: str, label: str, enabled: bool) -> None:
        if approval_key.startswith(("internet.search:", "internet.fetch:", "skill.download:")):
            raise ValueError("Web access is managed by protocol permissions; per-URL approvals are disabled.")
        now = time.time()
        if self._rust_storage:
            self._rust("set_approval", {"approval_key": approval_key, "label": label, "enabled": enabled, "updated_at": now})
            return
        self._db.execute(
            """insert into approvals (approval_key, label, enabled, created_at, updated_at)
               values (?, ?, ?, ?, ?)
               on conflict(approval_key) do update set label=excluded.label,
                   enabled=excluded.enabled, updated_at=excluded.updated_at""",
            (approval_key, label, int(enabled), now, now),
        )
        self._db.commit()

    def skills(self, enabled_only: bool = False, include_instructions: bool = False) -> list[dict]:
        if self._rust_storage:
            return self._rust("skills", {"enabled_only": enabled_only, "include_instructions": include_instructions}).get("items", [])
        rows = self._db.execute(
            "select id, name, description, instructions, source, enabled, built_in, created_at from skills "
            + ("where enabled=1 " if enabled_only else "")
            + "order by built_in desc, name collate nocase"
        ).fetchall()
        keys = ("id", "name", "description", "instructions", "source", "enabled", "built_in", "created_at")
        result = [dict(zip(keys, row)) for row in rows]
        for item in result:
            item["enabled"] = bool(item["enabled"])
            item["built_in"] = bool(item["built_in"])
            if not include_instructions:
                item.pop("instructions")
        return result

    def skill_enabled(self, skill_id: str) -> bool:
        if self._rust_storage:
            return bool(self._rust("skill_enabled", {"skill_id": skill_id}).get("value"))
        row = self._db.execute("select enabled from skills where id=?", (skill_id,)).fetchone()
        return bool(row and row[0])

    def required_skill_for_tool(self, tool_name: str) -> str | None:
        if self._rust_storage:
            result = self._rust("tool_required_skill", {"tool_name": tool_name})
            return result.get("required_skill")
        # Legacy Python mode remains supported during the staged migration.
        return {
            "web_search": "internet_read",
            "web_fetch": "internet_read",
            "web_request": "internet_read",
            "install_web_skill": "internet_read",
            "create_image": "image_generate",
            "create_audio_file": "audio_create",
            "create_lipsync_video": "video_lipsync",
        }.get(tool_name)

    def set_skill_enabled(self, skill_id: str, enabled: bool) -> None:
        if self._rust_storage:
            self._rust("set_skill_enabled", {"skill_id": skill_id, "enabled": enabled})
            return
        cur = self._db.execute("update skills set enabled=? where id=?", (int(enabled), skill_id))
        if cur.rowcount == 0:
            raise ValueError("That skill is not in Tara's library.")
        self._db.commit()

    def add_skill(self, name: str, instructions: str, source: str) -> str:
        clean_name = " ".join(name.split())[:100] or "Downloaded skill"
        if self._rust_storage:
            return str(self._rust("add_skill", {"name": clean_name, "instructions": instructions[:24_000], "source": source, "created_at": time.time()})["id"])
        base = re.sub(r"[^a-z0-9]+", "_", clean_name.lower()).strip("_")[:48] or "downloaded_skill"
        skill_id = f"web_{base}"
        suffix = 2
        while self._db.execute("select 1 from skills where id=?", (skill_id,)).fetchone():
            skill_id = f"web_{base}_{suffix}"
            suffix += 1
        self._db.execute(
            """insert into skills
            (id, name, description, instructions, source, enabled, built_in, created_at)
            values (?, ?, ?, ?, ?, 0, 0, ?)""",
            (skill_id, clean_name, "Downloaded text skill. Review it before enabling.", instructions[:24_000], source, time.time()),
        )
        self._db.commit()
        return skill_id

    def primary_voice_profile(self) -> dict:
        if self._rust_storage:
            return self._rust("primary_voice_profile", {})["profile"]
        row = self._db.execute(
            "select id,name,profile_type,source,engine_voice,embedding,protected,created_at,updated_at "
            "from voice_profiles where id='user_primary'"
        ).fetchone()
        keys = ("id", "name", "profile_type", "source", "engine_voice", "embedding", "protected", "created_at", "updated_at")
        profile = dict(zip(keys, row))
        profile["protected"] = bool(profile["protected"])
        profile["enrolled"] = bool(profile["embedding"])
        profile.pop("embedding")
        profile["sample_count"] = self._enrollment_count()
        return profile

    # Speaker identity profiles are separate from the TTS voice library above.
    # Each language stores its three local embeddings under one person profile.
    @staticmethod
    def _password_record(password: str) -> tuple[str, str, int]:
        if len(password) < 8:
            raise ValueError("The admin password must be at least 8 characters long.")
        if len(password) > 256:
            raise ValueError("The admin password is too long.")
        salt = secrets.token_bytes(16)
        iterations = 390_000
        digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
        return salt.hex(), digest.hex(), iterations

    def _admin_row(self):
        if self._rust_storage:
            row = self._rust("admin_row", {}).get("row")
            return tuple(row) if row else None
        return self._db.execute(
            "select profile_id,password_salt,password_hash,iterations from tara_admin where id=1"
        ).fetchone()

    def admin_status(self) -> dict:
        if self._rust_storage:
            result = self._rust("admin_status", {})
            return {"configured": bool(result["configured"]), "profile_id": result["profile_id"], "profile": self._with_language_names(result.get("profile"))}
        row = self._admin_row()
        return {
            "configured": bool(row),
            "profile_id": row[0] if row else "",
            "profile": self._speaker_profile(row[0]) if row else None,
        }

    def verify_admin_password(self, password: str) -> bool:
        if self._rust_storage:
            return bool(self._rust("verify_admin_password", {"password": password}).get("valid"))
        row = self._admin_row()
        if not row or not password or len(password) > 256:
            return False
        digest = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), bytes.fromhex(row[1]), int(row[3])
        ).hex()
        return hmac.compare_digest(digest, row[2])

    def change_admin_password(self, current_password: str, new_password: str) -> None:
        if self._rust_storage:
            self._rust("change_admin_password", {"current_password": current_password, "new_password": new_password})
            return
        if len(new_password) < 8 or len(new_password) > 256:
            raise ValueError("Admin password must be between 8 and 256 characters.")
        row = self._admin_row()
        if not row:
            raise ValueError("Admin password is not configured.")
        if not self.verify_admin_password(current_password):
            raise ValueError("The current admin password is incorrect.")
        salt = secrets.token_bytes(16)
        iterations = 390_000
        digest = hashlib.pbkdf2_hmac("sha256", new_password.encode("utf-8"), salt, iterations).hex()
        self._db.execute("update tara_admin set password_salt=?,password_hash=?,iterations=? where id=1", (salt.hex(), digest, iterations))
        self._db.commit()

    @staticmethod
    def _with_language_names(profile: dict | None) -> dict | None:
        if profile is None:
            return None
        from tara.languages import LANGUAGES

        result = dict(profile)
        languages = result.get("languages", [])
        result["language_names"] = [LANGUAGES.get(code, {}).get("name", code) for code in languages]
        return result

    def _speaker_profile(self, profile_id: str) -> dict | None:
        if self._rust_storage:
            result = self._rust("speaker_profile", {"profile_id": profile_id}).get("profile")
            return self._with_language_names(result)
        row = self._db.execute(
            "select id,name,active_language,is_primary,created_at from speaker_people where id=?",
            (profile_id,),
        ).fetchone()
        if not row:
            return None
        admin = self._admin_row()
        languages = self._db.execute(
            "select language,count(*) from speaker_embeddings where profile_id=? "
            "group by language having count(*)>=3 order by language", (profile_id,)
        ).fetchall()
        pending = self._db.execute(
            "select language,length(embeddings) from speaker_enrollment_sessions where profile_id=?",
            (profile_id,),
        ).fetchall()
        from tara.languages import LANGUAGES
        enrolled = [code for code, _count in languages]
        return {
            "id": row[0], "name": row[1], "active_language": row[2],
            "is_primary": bool(row[3]), "is_admin": bool(admin and admin[0] == row[0]),
            "created_at": row[4], "languages": enrolled,
            "language_names": [LANGUAGES.get(code, {}).get("name", code) for code in enrolled],
            "enrolled": bool(enrolled),
            "sample_counts": {code: int(count) for code, count in languages},
            "pending_languages": [language for language, _ in pending],
        }

    def speaker_profiles(self) -> list[dict]:
        if self._rust_storage:
            return [self._with_language_names(profile) for profile in self._rust("speaker_profiles", {}).get("profiles", [])]
        ids = [row[0] for row in self._db.execute(
            "select id from speaker_people order by created_at,id"
        ).fetchall()]
        return [profile for profile_id in ids if (profile := self._speaker_profile(profile_id))]

    def begin_speaker_enrollment(
        self, *, name: str, language: str, password: str = "", profile_id: str = "",
        initial_password: str = "", defer_authorization: bool = False,
    ) -> dict:
        from tara.languages import language as get_language
        get_language(language)
        name = " ".join(name.split())
        if len(name) > 60:
            raise ValueError("Profile names are limited to 60 characters.")
        if self._rust_storage:
            result = self._rust("begin_speaker_enrollment", {
                "name": name, "language": language, "password": password, "profile_id": profile_id,
                "initial_password": initial_password, "defer_authorization": defer_authorization,
                "new_profile_id": "speaker_" + secrets.token_hex(12), "created_at": time.time(), "updated_at": time.time(),
            })
            result["profile"] = self._with_language_names(result.get("profile"))
            return result
        admin = self._admin_row()
        if profile_id:
            if not admin:
                raise ValueError("Set the first admin password before adding voice profiles.")
            if not defer_authorization and not self.verify_admin_password(password):
                raise ValueError("The admin password is incorrect.")
            if not self._speaker_profile(profile_id):
                raise ValueError("Choose an existing voice profile.")
            target_id = profile_id
        else:
            if admin and not defer_authorization:
                if not self.verify_admin_password(password):
                    raise ValueError("The admin password is incorrect.")
            elif not admin and not defer_authorization:
                salt, digest, iterations = self._password_record(initial_password)
            target_id = "speaker_" + secrets.token_hex(12)
            now = time.time()
            self._db.execute(
                "insert into speaker_people(id,name,active_language,is_primary,created_at) values(?,?,?,0,?)",
                (target_id, name, language, now),
            )
            if not admin and not defer_authorization:
                self._db.execute(
                    "insert into tara_admin(id,profile_id,password_salt,password_hash,iterations,created_at) "
                    "values(1,?,?,?,?,?)", (target_id, salt, digest, iterations, now)
                )
                self._db.execute("update speaker_people set is_primary=1 where id=?", (target_id,))
            self._db.commit()
        existing = self._db.execute(
            "select count(*) from speaker_embeddings where profile_id=? and language=?",
            (target_id, language),
        ).fetchone()[0]
        if existing >= 3:
            raise ValueError("This profile already has an enrollment for that language.")
        self._db.execute(
            "insert or ignore into speaker_enrollment_sessions(profile_id,language,embeddings,updated_at) "
            "values(?,?, '[]', ?)", (target_id, language, time.time())
        )
        self._db.commit()
        pending = self._db.execute(
            "select embeddings from speaker_enrollment_sessions where profile_id=? and language=?",
            (target_id, language),
        ).fetchone()
        count = len(json.loads(pending[0])) if pending else 0
        return {"profile": self._speaker_profile(target_id), "language": language, "sample_count": count}

    def complete_speaker_enrollment(
        self, profile_id: str, name: str, *, password: str = "",
        initial_password: str = "", confirm_password: str = "", is_new: bool = True,
    ) -> dict:
        name = " ".join(name.split())
        existing_profile = self._speaker_profile(profile_id)
        if not existing_profile:
            raise ValueError("Voice profile not found.")
        if is_new and (not name or len(name) > 60):
            raise ValueError("Enter a profile name of 1 to 60 characters.")
        if self._rust_storage:
            result = self._rust("complete_speaker_enrollment", {
                "profile_id": profile_id, "name": name, "password": password,
                "initial_password": initial_password, "confirm_password": confirm_password,
                "is_new": is_new, "updated_at": time.time(),
            })
            return self._with_language_names(result.get("profile"))
        admin = self._admin_row()
        if admin:
            if not self.verify_admin_password(password):
                raise ValueError("The admin password is incorrect.")
        else:
            if len(initial_password) < 8 or len(initial_password) > 256:
                raise ValueError("Admin password must be at least 8 characters.")
            if initial_password != confirm_password:
                raise ValueError("The admin passwords do not match.")
            salt, digest, iterations = self._password_record(initial_password)
            now = time.time()
            self._db.execute(
                "insert into tara_admin(id,profile_id,password_salt,password_hash,iterations,created_at) "
                "values(1,?,?,?,?,?)", (profile_id, salt, digest, iterations, now)
            )
            self._db.execute("update speaker_people set is_primary=1 where id=?", (profile_id,))
        if is_new:
            self._db.execute("update speaker_people set name=? where id=?", (name, profile_id))
        self._db.commit()
        return self._speaker_profile(profile_id)

    def export_speaker_profile(self, profile_id: str) -> dict:
        if self._rust_storage:
            return self._rust("export_speaker_profile", {"profile_id": profile_id})["export"]
        profile = self._speaker_profile(profile_id)
        if not profile:
            raise ValueError("Voice profile not found.")
        rows = self._db.execute(
            "select language,sample_index,embedding,model_sha256,created_at from speaker_embeddings where profile_id=? order by language,sample_index",
            (profile_id,),
        ).fetchall()
        return {"format": "tara-speaker-profile-v1", "profile": profile, "embeddings": [
            {"language": row[0], "sample_index": row[1], "embedding": json.loads(row[2]), "model_sha256": row[3], "created_at": row[4]}
            for row in rows
        ]}

    def export_speaker_enrollment(self, profile_id: str, language: str) -> dict:
        if self._rust_storage:
            return self._rust("export_speaker_enrollment", {"profile_id": profile_id, "language": language})["export"]
        profile = self._speaker_profile(profile_id)
        if not profile or language not in profile["languages"]:
            raise ValueError("That profile has no completed enrollment for this language.")
        rows = self._db.execute(
            "select sample_index,embedding,model_sha256,created_at from speaker_embeddings "
            "where profile_id=? and language=? order by sample_index",
            (profile_id, language),
        ).fetchall()
        return {
            "format": "tara-speaker-enrollment-v1",
            "profile": {"id": profile["id"], "name": profile["name"]},
            "language": language,
            "embeddings": [
                {"sample_index": row[0], "embedding": json.loads(row[1]), "model_sha256": row[2], "created_at": row[3]}
                for row in rows
            ],
        }

    def rename_speaker_profile(self, profile_id: str, name: str) -> dict:
        name = " ".join(name.split())
        if not name or len(name) > 60:
            raise ValueError("Enter a profile name of 1 to 60 characters.")
        if self._rust_storage:
            return self._with_language_names(self._rust("rename_speaker_profile", {"profile_id": profile_id, "name": name})["profile"])
        cursor = self._db.execute("update speaker_people set name=? where id=?", (name, profile_id))
        if not cursor.rowcount:
            raise ValueError("Voice profile not found.")
        self._db.commit()
        return self._speaker_profile(profile_id)

    def cancel_speaker_enrollment(self, profile_id: str, language: str, *, discard_profile: bool = False) -> None:
        if self._rust_storage:
            self._rust("cancel_speaker_enrollment", {"profile_id": profile_id, "language": language, "discard_profile": discard_profile})
            return
        self._db.execute("delete from speaker_enrollment_sessions where profile_id=? and language=?", (profile_id, language))
        self._db.execute("delete from speaker_embeddings where profile_id=? and language=?", (profile_id, language))
        if discard_profile:
            self._db.execute("delete from speaker_people where id=? and not exists (select 1 from tara_admin where profile_id=?)", (profile_id, profile_id))
        self._db.commit()

    def delete_speaker_profile(self, profile_id: str) -> None:
        if self._rust_storage:
            self._rust("delete_speaker_profile", {"profile_id": profile_id})
            return
        if not self._speaker_profile(profile_id):
            raise ValueError("Voice profile not found.")
        self._db.execute("delete from speaker_embeddings where profile_id=?", (profile_id,))
        self._db.execute("delete from speaker_enrollment_sessions where profile_id=?", (profile_id,))
        self._db.execute("delete from tara_admin where profile_id=?", (profile_id,))
        self._db.execute("delete from speaker_people where id=?", (profile_id,))
        remaining = self._db.execute("select id from speaker_people where is_primary=1 limit 1").fetchone()
        if not remaining:
            replacement = self._db.execute(
                "select id from speaker_people where exists (select 1 from speaker_embeddings where profile_id=speaker_people.id) order by created_at limit 1"
            ).fetchone()
            if replacement:
                self._db.execute("update speaker_people set is_primary=1 where id=?", (replacement[0],))
        self._db.commit()

    def delete_speaker_enrollment(self, profile_id: str, language: str) -> dict:
        if self._rust_storage:
            return self._with_language_names(self._rust("delete_speaker_enrollment", {"profile_id": profile_id, "language": language})["profile"])
        profile = self._speaker_profile(profile_id)
        if not profile or language not in profile["languages"]:
            raise ValueError("That profile has no completed enrollment for this language.")
        self._db.execute(
            "delete from speaker_embeddings where profile_id=? and language=?", (profile_id, language)
        )
        self._db.execute(
            "delete from speaker_enrollment_sessions where profile_id=? and language=?", (profile_id, language)
        )
        remaining = [code for code in profile["languages"] if code != language]
        active_language = profile["active_language"]
        if active_language == language:
            active_language = remaining[0] if remaining else "en"
            self._db.execute("update speaker_people set active_language=? where id=?", (active_language, profile_id))
        self._db.commit()
        return self._speaker_profile(profile_id)

    def add_speaker_sample(
        self, profile_id: str, language: str, embedding: list[float], model_sha256: str,
        required_samples: int = 3,
    ) -> dict:
        if self._rust_storage:
            result = self._rust("add_speaker_sample", {"profile_id": profile_id, "language": language, "embedding": embedding, "model_sha256": model_sha256, "required_samples": required_samples, "created_at": time.time()})
            result["profile"] = self._with_language_names(result.get("profile"))
            return result
        session = self._db.execute(
            "select embeddings from speaker_enrollment_sessions where profile_id=? and language=?",
            (profile_id, language),
        ).fetchone()
        if not session:
            raise ValueError("Start or resume this language enrollment in Settings first.")
        samples = json.loads(session[0])
        if len(samples) >= required_samples:
            raise ValueError("This language enrollment is already complete.")
        samples.append(embedding)
        now = time.time()
        if len(samples) == required_samples:
            for index, vector in enumerate(samples, start=1):
                self._db.execute(
                    "insert into speaker_embeddings(profile_id,language,sample_index,embedding,model_sha256,created_at) "
                    "values(?,?,?,?,?,?)",
                    (profile_id, language, index, json.dumps(vector), model_sha256, now),
                )
            self._db.execute(
                "delete from speaker_enrollment_sessions where profile_id=? and language=?",
                (profile_id, language),
            )
            current = self._db.execute(
                "select active_language from speaker_people where id=?", (profile_id,)
            ).fetchone()
            enrolled = self._db.execute(
                "select 1 from speaker_embeddings where profile_id=? and language=? group by language having count(*)>=3",
                (profile_id, current[0] if current else ""),
            ).fetchone()
            if not enrolled:
                self._db.execute(
                    "update speaker_people set active_language=? where id=?", (language, profile_id)
                )
        else:
            self._db.execute(
                "update speaker_enrollment_sessions set embeddings=?,updated_at=? where profile_id=? and language=?",
                (json.dumps(samples), now, profile_id, language),
            )
        self._db.commit()
        profile = self._speaker_profile(profile_id)
        return {
            "sample_count": len(samples), "complete": len(samples) == required_samples,
            "profile": profile, "language": language,
        }

    def identify_speaker(
        self, embedding: list[float], model_sha256: str, threshold: float, language: str | None = None
    ) -> tuple[dict | None, str | None, float]:
        if self._rust_storage:
            result = self._rust("identify_speaker", {"embedding": embedding, "model_sha256": model_sha256, "threshold": threshold, "language": language})
            return self._with_language_names(result.get("profile")), result.get("language"), float(result.get("score", 0.0))
        if language:
            rows = self._db.execute(
                "select profile_id,language,embedding from speaker_embeddings where model_sha256=? and language=?",
                (model_sha256, language),
            ).fetchall()
        else:
            rows = self._db.execute(
                "select profile_id,language,embedding from speaker_embeddings where model_sha256=?",
                (model_sha256,),
            ).fetchall()
        norm = sum(value * value for value in embedding) ** 0.5 or 1
        normalized = [value / norm for value in embedding]
        best: tuple[str, str, float] | None = None
        for profile_id, language, raw in rows:
            vector = json.loads(raw)
            if len(vector) != len(normalized):
                continue
            score = sum(left * right for left, right in zip(vector, normalized))
            if best is None or score > best[2]:
                best = (profile_id, language, score)
        if not best or best[2] < threshold:
            return None, None, best[2] if best else 0.0
        return self._speaker_profile(best[0]), best[1], best[2]

    def set_primary_speaker(self, profile_id: str, password: str) -> dict:
        if self._rust_storage:
            return self._with_language_names(self._rust("set_primary_speaker", {"profile_id": profile_id, "password": password})["profile"])
        if not self.verify_admin_password(password):
            raise ValueError("The admin password is incorrect.")
        profile = self._speaker_profile(profile_id)
        if not profile or not profile["enrolled"]:
            raise ValueError("Choose a profile with at least one completed language enrollment.")
        self._db.execute("update speaker_people set is_primary=0")
        self._db.execute("update speaker_people set is_primary=1 where id=?", (profile_id,))
        self._db.commit()
        return self._speaker_profile(profile_id)

    def transfer_admin(self, profile_id: str, password: str) -> dict:
        if self._rust_storage:
            return self._with_language_names(self._rust("transfer_admin", {"profile_id": profile_id, "password": password})["profile"])
        if not self.verify_admin_password(password):
            raise ValueError("The admin password is incorrect.")
        profile = self._speaker_profile(profile_id)
        if not profile or not profile["enrolled"]:
            raise ValueError("Choose a profile with at least one completed language enrollment.")
        self._db.execute("update tara_admin set profile_id=? where id=1", (profile_id,))
        self._db.commit()
        return self._speaker_profile(profile_id)

    def set_speaker_language(self, profile_id: str, language: str) -> dict:
        from tara.languages import language as get_language
        get_language(language)
        if self._rust_storage:
            return self._with_language_names(self._rust("set_speaker_language", {"profile_id": profile_id, "language": language})["profile"])
        completed = self._db.execute(
            "select count(*) from speaker_embeddings where profile_id=? and language=?",
            (profile_id, language),
        ).fetchone()[0]
        if completed < 3:
            raise ValueError("Enroll this profile in that language before switching to it.")
        self._db.execute("update speaker_people set active_language=? where id=?", (language, profile_id))
        self._db.commit()
        return self._speaker_profile(profile_id)

    def default_speaker_profile(self) -> dict | None:
        if self._rust_storage:
            return self._with_language_names(self._rust("default_speaker_profile", {}).get("profile"))
        row = self._db.execute("select id from speaker_people where is_primary=1 limit 1").fetchone()
        return self._speaker_profile(row[0]) if row else None

    def sync_tts_voices(self, voices: list[dict]) -> None:
        now = time.time()
        if self._rust_storage:
            self._rust("sync_tts_voices", {"voices": voices, "updated_at": now})
            return
        for voice in voices:
            voice_id = f"macos:{voice['id']}"
            self._db.execute(
                """insert into voice_profiles
                   (id,name,profile_type,source,engine_voice,embedding,protected,created_at,updated_at)
                   values (?,?,'tts',?,?, '',0,?,?)
                   on conflict(id) do update set name=excluded.name,source=excluded.source,
                     engine_voice=excluded.engine_voice,updated_at=excluded.updated_at""",
                (voice_id, voice["name"], voice["source"], voice["id"], now, now),
            )
        self._db.commit()

    def voice_library(self, installed_voices: list[dict]) -> list[dict]:
        if self._rust_storage:
            voices = self._rust("voice_library", {}).get("items", [])
        else:
            rows = self._db.execute(
            "select id,name,profile_type,source,engine_voice,protected,created_at,updated_at "
            "from voice_profiles where profile_type='tts' order by name collate nocase"
            ).fetchall()
            keys = ("id", "name", "profile_type", "source", "engine_voice", "protected", "created_at", "updated_at")
            voices = [dict(zip(keys, row)) for row in rows]
        installed_by_id = {voice["id"]: voice for voice in installed_voices}
        stored_engine_voices = {voice["engine_voice"] for voice in voices}
        for voice in installed_voices:
            if voice["id"] in stored_engine_voices:
                continue
            voices.append({
                "id": f"macos:{voice['id']}",
                "name": voice["name"],
                "profile_type": "tts",
                "source": voice["source"],
                "engine_voice": voice["id"],
                "protected": False,
                "created_at": 0,
                "updated_at": 0,
            })
        for voice in voices:
            voice["protected"] = bool(voice["protected"])
            installed = installed_by_id.get(voice["engine_voice"], {})
            voice["installed"] = bool(installed)
            voice["locale"] = installed.get("locale", "Not installed")
            voice["sample"] = installed.get("sample", "")
        return sorted(voices, key=lambda voice: str(voice["name"]).casefold())

    def _enrollment_count(self) -> int:
        if self._rust_storage:
            return int(self._rust("primary_voice_profile", {})["profile"]["sample_count"])
        row = self._db.execute("select embeddings from voice_enrollment where id=1").fetchone()
        return len(json.loads(row[0])) if row else 0

    def begin_voice_enrollment(self) -> None:
        if self._rust_storage:
            self._rust("begin_voice_enrollment", {"updated_at": time.time()})
            return
        profile = self._db.execute("select embedding from voice_profiles where id='user_primary'").fetchone()
        if profile and profile[0]:
            raise ValueError("Your primary voice is already enrolled and protected from changes.")
        self._db.execute(
            "insert or ignore into voice_enrollment(id,embeddings,updated_at) values(1,'[]',?)",
            (time.time(),),
        )
        self._db.commit()

    def add_voice_sample(self, embedding: list[float], required_samples: int = 3) -> int:
        if self._rust_storage:
            return int(self._rust("add_voice_sample", {"embedding": embedding, "required_samples": required_samples, "updated_at": time.time()})["count"])
        current = self._db.execute("select embeddings from voice_enrollment where id=1").fetchone()
        embeddings = json.loads(current[0]) if current else []
        if len(embeddings) >= required_samples:
            raise ValueError("Voice enrollment is already complete.")
        embeddings.append(embedding)
        now = time.time()
        self._db.execute(
            """insert into voice_enrollment(id,embeddings,updated_at) values(1,?,?)
               on conflict(id) do update set embeddings=excluded.embeddings,updated_at=excluded.updated_at""",
            (json.dumps(embeddings), now),
        )
        if len(embeddings) == required_samples:
            dimension = min(map(len, embeddings))
            mean = [sum(sample[index] for sample in embeddings) / len(embeddings) for index in range(dimension)]
            norm = sum(value * value for value in mean) ** 0.5 or 1
            centroid = [value / norm for value in mean]
            self._db.execute(
                "update voice_profiles set embedding=?,updated_at=? where id='user_primary' and embedding=''",
                (json.dumps(centroid), now),
            )
            self._db.execute("delete from voice_enrollment where id=1")
        self._db.commit()
        return len(embeddings)

    def verify_primary_voice(self, embedding: list[float], threshold: float) -> tuple[bool, float]:
        if self._rust_storage:
            result = self._rust("verify_primary_voice", {"embedding": embedding, "threshold": threshold})
            return bool(result["valid"]), float(result["score"])
        row = self._db.execute("select embedding from voice_profiles where id='user_primary'").fetchone()
        if not row or not row[0]:
            return True, 0.0
        enrolled = json.loads(row[0])
        if len(enrolled) != len(embedding):
            return False, 0.0
        norm = sum(value * value for value in embedding) ** 0.5 or 1
        normalized = [value / norm for value in embedding]
        score = sum(left * right for left, right in zip(enrolled, normalized))
        return score >= threshold, score

    def teachings(self, limit: int = 40, user_id: str | None = None) -> list[str]:
        if self._rust_storage:
            return [str(item["text"]) for item in self._rust("teachings", {"limit": limit, "user_id": user_id or self.user_id}).get("items", [])]
        rows = self._db.execute(
            "select text from teachings where user_id=? order by id desc limit ?",
            (user_id or self.user_id, limit),
        ).fetchall()
        return [row[0] for row in reversed(rows)]

    def create_conversation(self, conversation_id: str, title: str = "New Chat", user_id: str | None = None, kind: str = "chat") -> dict:
        now = time.time()
        owner = user_id or self.user_id
        unique_title = self._available_title(title, owner)
        if self._rust_storage:
            result = self._rust("create_conversation", {"conversation_id": conversation_id, "title": unique_title, "title_key": self._title_key(unique_title), "user_id": owner, "kind": kind, "created_at": now})
            return result["conversation"]
        self._db.execute(
            "insert or ignore into conversations(id,title,created_at,updated_at,user_id,title_key,kind) values(?,?,?,?,?,?,?)",
            (conversation_id, unique_title, now, now, owner, self._title_key(unique_title), kind if kind == "video" else "chat"),
        )
        self._db.commit()
        return {"id": conversation_id, "title": unique_title, "updated_at": now, "message_count": 0, "kind": kind if kind == "video" else "chat"}

    def conversations(self, user_id: str | None = None) -> list[dict]:
        if self._rust_storage:
            return self._rust("conversations", {"user_id": user_id or self.user_id}).get("items", [])
        rows = self._db.execute(
            "select c.id,c.title,c.updated_at,count(e.id),c.kind from conversations c "
            "left join episodes e on e.conversation_id=c.id and e.user_id=c.user_id "
            "where c.user_id=? group by c.id order by c.updated_at desc",
            (user_id or self.user_id,),
        ).fetchall()
        return [{"id": row[0], "title": row[1], "updated_at": row[2], "message_count": row[3], "kind": row[4]} for row in rows]

    def conversation_user(self, conversation_id: str) -> str | None:
        if self._rust_storage:
            return self._rust("conversation_user", {"conversation_id": conversation_id}).get("value")
        row = self._db.execute("select user_id from conversations where id=?", (conversation_id,)).fetchone()
        return row[0] if row else None

    def needs_conversation_title(self, conversation_id: str) -> bool:
        if self._rust_storage:
            return bool(self._rust("needs_conversation_title", {"conversation_id": conversation_id, "user_id": self.user_id}).get("value"))
        row = self._db.execute(
            "select title from conversations where id=? and user_id=?",
            (conversation_id, self.user_id),
        ).fetchone()
        return row is None or row[0] == "New Chat"

    def rename_conversation(self, conversation_id: str, title: str, user_id: str | None = None) -> bool:
        cleaned = " ".join(title.split())[:80]
        if not cleaned:
            raise ValueError("A conversation name can't be empty.")
        owner = user_id or self.user_id
        if self._rust_storage:
            result = self._rust_raw("rename_conversation", {"conversation_id": conversation_id, "title": cleaned, "title_key": self._title_key(cleaned), "user_id": owner, "updated_at": time.time()})
            if result.get("code") == "title_conflict":
                raise ConversationTitleConflict(result.get("existing_title", ""), result.get("existing_id", ""))
            if result.get("ok") is not True:
                raise ValueError("The conversation could not be renamed.")
            return bool(result.get("changed"))
        self._db.execute("begin immediate")
        try:
            if not self._db.execute("select 1 from conversations where id=? and user_id=?", (conversation_id, owner)).fetchone():
                self._db.rollback()
                return False
            conflict = self._db.execute(
                "select id,title from conversations where user_id=? and title_key=? and id<>? limit 1",
                (owner, self._title_key(cleaned), conversation_id),
            ).fetchone()
            if conflict:
                raise ConversationTitleConflict(conflict[1], conflict[0])
            self._db.execute(
                "update conversations set title=?,title_key=?,updated_at=? where id=? and user_id=?",
                (cleaned, self._title_key(cleaned), time.time(), conversation_id, owner),
            )
            self._db.commit()
            return True
        except Exception:
            self._db.rollback()
            raise

    def merge_conversations(self, source_id: str, target_id: str, user_id: str | None = None) -> bool:
        owner = user_id or self.user_id
        if source_id == target_id:
            raise ValueError("Choose two different conversations to merge.")
        if self._rust_storage:
            return bool(self._rust("merge_conversations", {"source_id": source_id, "target_id": target_id, "user_id": owner}).get("changed"))
        self._db.execute("begin immediate")
        try:
            rows = self._db.execute(
                "select id,updated_at from conversations where user_id=? and id in (?,?)",
                (owner, source_id, target_id),
            ).fetchall()
            if len(rows) != 2:
                self._db.rollback()
                return False
            target_updated = max(row[1] for row in rows)
            self._db.execute(
                "update episodes set conversation_id=? where conversation_id=? and user_id=?",
                (target_id, source_id, owner),
            )
            self._db.execute("update conversations set updated_at=? where id=? and user_id=?", (target_updated, target_id, owner))
            self._db.execute("delete from conversations where id=? and user_id=?", (source_id, owner))
            self._db.commit()
            return True
        except Exception:
            self._db.rollback()
            raise

    def delete_conversation(self, conversation_id: str, user_id: str | None = None) -> bool:
        owner = user_id or self.user_id
        if self._rust_storage:
            return bool(self._rust("delete_conversation", {"conversation_id": conversation_id, "user_id": owner}).get("changed"))
        if not self._db.execute("select 1 from conversations where id=? and user_id=?", (conversation_id, owner)).fetchone():
            return False
        episode_ids = [str(row[0]) for row in self._db.execute("select id from episodes where conversation_id=? and user_id=?", (conversation_id, owner))]
        if self._fts_available and episode_ids:
            self._db.executemany("delete from memory_search where kind='episode' and item_id=?", [(item_id,) for item_id in episode_ids])
        self._db.execute("delete from episodes where conversation_id=? and user_id=?", (conversation_id, owner))
        self._db.execute("delete from conversations where id=? and user_id=?", (conversation_id, owner))
        self._db.commit()
        return True

    def delete_episode(self, episode_id: int, conversation_id: str, user_id: str | None = None) -> bool | None:
        """Delete one saved user/assistant turn and remove its search entry."""
        owner = user_id or self.user_id
        if self._rust_storage:
            result = self._rust("delete_episode", {"episode_id": episode_id, "conversation_id": conversation_id, "user_id": owner})
            return bool(result.get("conversation_deleted")) if result.get("deleted") else None
        self._db.execute("begin immediate")
        try:
            row = self._db.execute(
                "select id from episodes where id=? and conversation_id=? and user_id=?",
                (episode_id, conversation_id, owner),
            ).fetchone()
            if not row:
                self._db.rollback()
                return None
            if self._fts_available:
                self._db.execute(
                    "delete from memory_search where kind='episode' and item_id=?",
                    (str(episode_id),),
                )
            self._db.execute(
                "delete from episodes where id=? and conversation_id=? and user_id=?",
                (episode_id, conversation_id, owner),
            )
            latest = self._db.execute(
                "select max(created_at) from episodes where conversation_id=? and user_id=?",
                (conversation_id, owner),
            ).fetchone()[0]
            conversation_deleted = latest is None
            if conversation_deleted:
                self._db.execute("delete from conversations where id=? and user_id=?", (conversation_id, owner))
            else:
                self._db.execute(
                    "update conversations set updated_at=? where id=? and user_id=?",
                    (latest, conversation_id, owner),
                )
            self._db.commit()
            return conversation_deleted
        except Exception:
            self._db.rollback()
            raise

    def update_artifact_reference(self, token: str, replacement: str, user_id: str | None = None) -> int:
        """Replace a generated-media marker in saved replies with its download notice."""
        owner = user_id or self.user_id
        if self._rust_storage:
            return int(self._rust("update_artifact_reference", {"token": token, "replacement": replacement, "user_id": owner}).get("count", 0))
        pattern = re.compile(r"!\[([^\]]*)\]\(tara-artifact:" + re.escape(token) + r"\)", re.I)
        rows = self._db.execute(
            "select id,outcome from episodes where user_id=? and outcome like ?",
            (owner, f"%tara-artifact:{token}%"),
        ).fetchall()
        updated = 0
        for episode_id, outcome in rows:
            revised, count = pattern.subn(replacement, outcome)
            if count:
                self._db.execute("update episodes set outcome=? where id=? and user_id=?", (revised, episode_id, owner))
                if self._fts_available:
                    row = self._db.execute("select user_text,actions from episodes where id=? and user_id=?", (episode_id, owner)).fetchone()
                    self._db.execute("delete from memory_search where kind='episode' and item_id=?", (str(episode_id),))
                    self._db.execute("insert into memory_search values('episode',?,?)", (str(episode_id), f"{row[0]} {row[1]} {revised}"))
                updated += count
        self._db.commit()
        return updated

    def episode_outcome(self, episode_id: int, conversation_id: str, user_id: str | None = None) -> str | None:
        owner = user_id or self.user_id
        if self._rust_storage:
            return self._rust("episode_outcome", {"episode_id": episode_id, "conversation_id": conversation_id, "user_id": owner}).get("value")
        row = self._db.execute(
            "select outcome from episodes where id=? and conversation_id=? and user_id=?",
            (episode_id, conversation_id, owner),
        ).fetchone()
        return str(row[0]) if row else None

    def conversation_history(self, conversation_id: str, limit: int = 10_000) -> list[dict]:
        if self._rust_storage:
            return self._rust("conversation_history", {"conversation_id": conversation_id, "user_id": self.user_id, "limit": limit}).get("items", [])
        rows = self._db.execute(
            "select id,user_text,actions,outcome,created_at,duration_seconds,versions from episodes "
            "where user_id=? and conversation_id=? order by id desc limit ?",
            (self.user_id, conversation_id, limit),
        ).fetchall()
        return [
            {"id": row[0], "user_text": row[1], "actions": json.loads(row[2]), "outcome": row[3], "created_at": row[4], "duration_seconds": row[5], "versions": json.loads(row[6] or "[]")}
            for row in reversed(rows)
        ]

    def add_episode(self, user_text: str, actions: list[dict], outcome: str, conversation_id: str = "default", conversation_title: str | None = None, duration_seconds: int = 0, replace_episode_id: int | None = None) -> int:
        now = time.time()
        if self._rust_storage:
            candidate = " ".join((conversation_title or user_text).split())[:80] or "New Chat"
            title = self._available_title(candidate, self.user_id, exclude_id=conversation_id)
            result = self._rust("add_episode", {"user_text": user_text, "actions": actions, "outcome": outcome, "conversation_id": conversation_id, "conversation_title": title, "title_key": self._title_key(title), "user_id": self.user_id, "created_at": now, "duration_seconds": max(0, int(duration_seconds)), "replace_episode_id": replace_episode_id})
            return int(result["id"])
        self._db.execute("begin immediate")
        try:
            existing = self._db.execute("select user_id,title from conversations where id=?", (conversation_id,)).fetchone()
            if existing and existing[0] != self.user_id:
                raise ValueError("That conversation belongs to another user.")
            generated_title = " ".join((conversation_title or user_text).split())[:80] or "New Chat"
            if existing is None:
                title = self._available_title(generated_title, self.user_id)
                self._db.execute(
                    "insert into conversations(id,title,created_at,updated_at,user_id,title_key) values(?,?,?,?,?,?)",
                    (conversation_id, title, now, now, self.user_id, self._title_key(title)),
                )
            elif existing[1] == "New Chat":
                title = self._available_title(generated_title, self.user_id, exclude_id=conversation_id)
                self._db.execute(
                    "update conversations set title=?,title_key=?,updated_at=? where id=? and user_id=?",
                    (title, self._title_key(title), now, conversation_id, self.user_id),
                )
            else:
                self._db.execute("update conversations set updated_at=? where id=? and user_id=?", (now, conversation_id, self.user_id))
            if replace_episode_id:
                row = self._db.execute(
                    "select user_text,actions,outcome,created_at,duration_seconds,versions from episodes where id=? and conversation_id=? and user_id=?",
                    (replace_episode_id, conversation_id, self.user_id),
                ).fetchone()
                if not row:
                    raise ValueError("That message pair no longer exists and cannot be edited.")
                versions = json.loads(row[5] or "[]")
                previous = {"user": row[0], "actions": json.loads(row[1]), "assistant": row[2], "created_at": row[3], "duration_seconds": row[4]}
                if row[2] != PENDING_EPISODE_OUTCOME and (not versions or versions[-1] != previous):
                    versions.append(previous)
                self._db.execute(
                    "update episodes set user_text=?,actions=?,outcome=?,created_at=?,duration_seconds=?,versions=? where id=? and conversation_id=? and user_id=?",
                    (user_text, json.dumps(actions), outcome, now, max(0, int(duration_seconds)), json.dumps(versions), replace_episode_id, conversation_id, self.user_id),
                )
                cur_id = replace_episode_id
                if self._fts_available:
                    self._db.execute("delete from memory_search where kind='episode' and item_id=?", (str(cur_id),))
            else:
                cur = self._db.execute(
                    "insert into episodes (user_text, actions, outcome, created_at, conversation_id, user_id, duration_seconds) values (?, ?, ?, ?, ?, ?, ?)",
                    (user_text, json.dumps(actions), outcome, now, conversation_id, self.user_id, max(0, int(duration_seconds))),
                )
                cur_id = cur.lastrowid
            if self._fts_available:
                self._db.execute(
                    "insert into memory_search values('episode',?,?)",
                    (str(cur_id), f"{user_text} {json.dumps(actions)} {outcome}"),
                )
            self._db.commit()
            return int(cur_id)
        except Exception:
            self._db.rollback()
            raise

    def relevant_memories(self, query: str, limit: int = 5, conversation_id: str | None = None) -> list[dict]:
        """Retrieve the most relevant teachings and past turns using local SQLite FTS5."""
        if self._rust_storage and self._fts_available:
            terms = list(dict.fromkeys(TOKEN.findall(query.lower())))
            if not terms:
                return []
            match = " OR ".join('"' + term.replace('"', '""') + '"' for term in terms[:24])
            return self._rust("relevant_memories", {"match": match, "limit": limit, "conversation_id": conversation_id, "user_id": self.user_id}).get("items", [])
        if not self._fts_available:
            teachings = self.teachings(limit=200)
            ranked = sorted(
                ((_overlap(query, text), {"kind": "teaching", "text": text}) for text in teachings),
                key=lambda item: item[0], reverse=True,
            )
            result = [item for score, item in ranked if score > 0][:limit]
            result.extend({"kind": "episode", **item} for item in self.similar_episodes(query, limit=max(0, limit - len(result)), conversation_id=conversation_id))
            return result
        terms = list(dict.fromkeys(TOKEN.findall(query.lower())))
        if not terms:
            return []
        match = " OR ".join('"' + term.replace('"', '""') + '"' for term in terms[:24])
        episode_filter = "e.user_id=?" if conversation_id is None else "e.user_id=? and e.conversation_id=?"
        params = (match, self.user_id, self.user_id, limit) if conversation_id is None else (match, self.user_id, self.user_id, conversation_id, limit)
        rows = self._db.execute(
            "select kind,item_id,searchable,bm25(memory_search) score from memory_search "
            "where memory_search match ? and ((kind='teaching' and exists "
            "(select 1 from teachings t where t.id=cast(item_id as integer) and t.user_id=?)) or "
            f"(kind='episode' and exists (select 1 from episodes e where e.id=cast(item_id as integer) and {episode_filter}))) "
            "order by score limit ?", params
        ).fetchall()
        result = []
        for kind, item_id, searchable, _score in rows:
            if kind == "teaching":
                row = self._db.execute("select text from teachings where id=? and user_id=?", (int(item_id), self.user_id)).fetchone()
                if row:
                    result.append({"kind": kind, "text": row[0]})
            else:
                row = self._db.execute(
                    "select user_text,actions,outcome from episodes where id=? and user_id=?", (int(item_id), self.user_id)
                ).fetchone()
                if row:
                    result.append({"kind": kind, "user_text": row[0], "actions": json.loads(row[1]), "outcome": row[2]})
        return result

    def recent_episodes(self, limit: int | None = 8, conversation_id: str | None = None) -> list[dict]:
        """Return turns chronologically; pass limit=None for the full conversation."""
        if self._rust_storage:
            return self._rust("recent_episodes", {"limit": 20_000 if limit is None else limit, "conversation_id": conversation_id, "user_id": self.user_id}).get("items", [])
        if conversation_id is None:
            query = "select user_text, actions, outcome from episodes where user_id=?"
            values: tuple = (self.user_id,)
        else:
            query = "select user_text, actions, outcome from episodes where user_id=? and conversation_id=?"
            values = (self.user_id, conversation_id)
        if limit is None:
            rows = self._db.execute(query + " order by id asc", values).fetchall()
            return [
                {"user_text": user_text, "actions": json.loads(actions), "outcome": outcome}
                for user_text, actions, outcome in rows
            ]
        rows = self._db.execute(query + " order by id desc limit ?", (*values, limit)).fetchall()
        return [
            {"user_text": user_text, "actions": json.loads(actions), "outcome": outcome}
            for user_text, actions, outcome in reversed(rows)
        ]

    def similar_episodes(self, query: str, limit: int = 3, conversation_id: str | None = None) -> list[dict]:
        if self._rust_storage:
            rows = self._rust("similar_candidates", {"conversation_id": conversation_id, "user_id": self.user_id}).get("items", [])
            ranked = []
            for item in rows:
                action_text = " ".join(f"{action.get('tool', '')} {action.get('result', '')}" for action in item["actions"])
                score = _overlap(query, f"{item['user_text']} {action_text} {item['outcome']}")
                if score >= 0.25:
                    ranked.append((score, item))
            ranked.sort(key=lambda item: item[0], reverse=True)
            return [item for _score, item in ranked[:limit]]
        if conversation_id is None:
            rows = self._db.execute("select user_text, actions, outcome from episodes where user_id=? order by id desc limit 200", (self.user_id,)).fetchall()
        else:
            rows = self._db.execute("select user_text, actions, outcome from episodes where user_id=? and conversation_id=? order by id desc limit 200", (self.user_id, conversation_id)).fetchall()
        ranked: list[tuple[float, dict]] = []
        for user_text, actions, outcome in rows:
            action_text = " ".join(
                f"{action.get('tool', '')} {action.get('result', '')}"
                for action in json.loads(actions)
            )
            score = _overlap(query, f"{user_text} {action_text} {outcome}")
            if score < 0.25:
                continue
            ranked.append(
                (
                    score,
                    {
                        "user_text": user_text,
                        "actions": json.loads(actions),
                        "outcome": outcome,
                    },
                )
            )
        ranked.sort(key=lambda item: item[0], reverse=True)
        return [item[1] for item in ranked[:limit]]


def _tokens(text: str) -> set[str]:
    return set(TOKEN.findall(text.lower()))


def _overlap(query: str, other: str) -> float:
    left = _tokens(query)
    right = _tokens(other)
    if not left or not right:
        return 0.0
    return len(left & right) / len(left)

