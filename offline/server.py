#!/usr/bin/env python3
"""CBT SMAICH Offline LAN Server — Full Online Feature Parity.
Python 3.10+, standard library only (zero pip install, zero internet/CDN).
"""
from __future__ import annotations

import argparse
import collections
import datetime
import hashlib
import hmac
import json
import mimetypes
import os
import random
import re
import secrets
import sqlite3
import threading
import time
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse

from office_io import extract_docx_text, read_xlsx_rows, write_xlsx_bytes

ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
DB = DATA_DIR / "cbt_offline.db"
UPLOADS = DATA_DIR / "uploads"
WEB = ROOT / "web"

DATA_DIR.mkdir(parents=True, exist_ok=True)
UPLOADS.mkdir(parents=True, exist_ok=True)

SESSION_TTL = 8 * 60 * 60
SESSIONS_CACHE: dict[str, dict] = {}
SESSIONS_LOCK = threading.Lock()
LOGIN_FAILURES: dict[str, collections.deque] = collections.defaultdict(collections.deque)
LOGIN_LOCK = threading.Lock()

EXCEL_HEADERS = [
    "Tipe Soal (PG / PGK / Menjodohkan / Essay)",
    "Nomor Soal",
    "Bobot Soal",
    "Teks Pertanyaan",
    "Link Media Pertanyaan (URL Gambar/Audio/Video)",
    "Opsi A",
    "Link Media Opsi A (URL Gambar)",
    "Opsi B",
    "Link Media Opsi B (URL Gambar)",
    "Opsi C",
    "Link Media Opsi C (URL Gambar)",
    "Opsi D",
    "Link Media Opsi D (URL Gambar)",
    "Opsi E",
    "Link Media Opsi E (URL Gambar)",
    "Kunci Jawaban / Pasangan Menjodohkan",
]

ALLOWED_UPLOAD_EXTS = {
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg",
    ".mp3", ".wav", ".ogg", ".m4a",
    ".mp4", ".webm", ".mov",
}


# ---------------------------------------------------------------------------
# DB & HELPERS
# ---------------------------------------------------------------------------
def connect() -> sqlite3.Connection:
    c = sqlite3.connect(DB, timeout=30, check_same_thread=True)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    c.execute("PRAGMA busy_timeout=30000")
    c.execute("PRAGMA synchronous=NORMAL")
    c.execute("PRAGMA cache_size=-20000")
    return c


def hash_pw(pw: str, salt: bytes | None = None) -> str:
    salt = salt or os.urandom(16)
    key = hashlib.scrypt(pw.encode("utf-8"), salt=salt, n=2**14, r=8, p=1)
    return salt.hex() + ":" + key.hex()


def verify_pw(pw: str, stored: str) -> bool:
    try:
        salt_hex, expected = stored.split(":")
        actual = hash_pw(pw, bytes.fromhex(salt_hex)).split(":")[1]
        return hmac.compare_digest(actual, expected)
    except Exception:
        return False


def now_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def normalize_list(val) -> list[str]:
    if val is None:
        return []
    if isinstance(val, str):
        s = val.strip()
        if not s:
            return []
        if s.startswith("["):
            try:
                parsed = json.loads(s)
                if isinstance(parsed, list):
                    return [str(x).strip() for x in parsed if str(x).strip()]
            except Exception:
                pass
        return [x.strip() for x in s.split(",") if x.strip()]
    if isinstance(val, list):
        return [str(x).strip() for x in val if str(x).strip()]
    return [str(val).strip()] if str(val).strip() else []


def kelas_key_of(kelas_list: list[str]) -> str:
    clean = sorted({str(k).strip() for k in kelas_list if str(k).strip()})
    return ", ".join(clean) if clean else "Umum"


def parse_json_safe(raw, default):
    if raw is None or raw == "":
        return default
    if isinstance(raw, (dict, list)):
        return raw
    try:
        return json.loads(raw)
    except Exception:
        return default


def get_setting(c: sqlite3.Connection, key: str, default=None):
    row = c.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    if not row:
        return default
    return parse_json_safe(row["value"], default)


def set_setting(c: sqlite3.Connection, key: str, val):
    c.execute(
        "INSERT INTO settings(key,value,updated_at) VALUES(?,?,?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
        (key, json.dumps(val, ensure_ascii=False), now_iso()),
    )


def merge_academic_master(c: sqlite3.Connection, mapel_items=None, kelas_items=None):
    cur = get_setting(c, "data_akademik", {"list_mapel": [], "list_kelas": []}) or {}
    m_set = set(normalize_list(cur.get("list_mapel", [])))
    k_set = set(normalize_list(cur.get("list_kelas", [])))
    changed = False
    for m in (mapel_items or []):
        ms = str(m).strip()
        if ms and ms not in m_set:
            m_set.add(ms)
            changed = True
    for k in (kelas_items or []):
        ks = str(k).strip()
        if ks and ks not in k_set:
            k_set.add(ks)
            changed = True
    if changed or not c.execute("SELECT 1 FROM settings WHERE key='data_akademik'").fetchone():
        set_setting(
            c,
            "data_akademik",
            {
                "list_mapel": sorted(m_set, key=lambda x: x.lower()),
                "list_kelas": sorted(k_set, key=lambda x: [int(p) if p.isdigit() else p.lower() for p in re.split(r"(\d+)", x)]),
            },
        )


def serialize_user(row: sqlite3.Row) -> dict:
    keys = row.keys()
    roles_raw = parse_json_safe(row["roles"], None) if "roles" in keys else None
    if not isinstance(roles_raw, list) or not roles_raw:
        base_role = str(row["role"] or "siswa").lower()
        roles_raw = [base_role]
    roles = [str(r).strip().lower() for r in roles_raw if str(r).strip()]
    kelas = parse_json_safe(row["kelas"], None) if "kelas" in keys else None
    if not isinstance(kelas, list):
        legacy_k = str(row["class_name"] or "").strip() if "class_name" in keys else ""
        kelas = [legacy_k] if legacy_k else []
    mapel = parse_json_safe(row["mapel"], []) if "mapel" in keys else []
    if not isinstance(mapel, list):
        mapel = []
    return {
        "id": row["id"],
        "uid": str(row["id"]),
        "username": row["username"],
        "name": row["name"],
        "nama": row["name"],
        "role": roles,
        "primary_role": roles[0] if roles else "siswa",
        "kelas": kelas,
        "class_name": kelas[0] if kelas else "",
        "mapel": mapel,
        "active": bool(row["active"]),
        "created_at": row["created_at"] if "created_at" in keys else "",
    }


def user_roles(u: dict) -> list[str]:
    r = u.get("role", [])
    if isinstance(r, list):
        return [str(x).lower() for x in r if str(x).strip()]
    return [str(r).lower()] if r else []


def is_admin(u: dict) -> bool:
    return "admin" in user_roles(u)


def is_guru(u: dict) -> bool:
    rs = user_roles(u)
    return "guru" in rs or any(r not in ("siswa", "admin") for r in rs)


def is_staff(u: dict) -> bool:
    return is_admin(u) or is_guru(u)


def serialize_question(row: sqlite3.Row, include_answer: bool = True) -> dict:
    keys = row.keys()
    kelas = parse_json_safe(row["kelas"], []) if "kelas" in keys else []
    if not isinstance(kelas, list) or not kelas:
        g = str(row["grade"] or "").strip() if "grade" in keys else ""
        kelas = normalize_list(g) if g else ["Umum"]
    opsi_raw = parse_json_safe(row["options"], {})
    if isinstance(opsi_raw, list):
        # Migrate legacy list format [{key:'A', text:'...'}]
        opsi = {str(item.get("key", "")).upper(): str(item.get("text", "")) for item in opsi_raw if isinstance(item, dict)}
    elif isinstance(opsi_raw, dict):
        opsi = {k.upper(): str(v or "") for k, v in opsi_raw.items()}
    else:
        opsi = {}
    opsi_media = parse_json_safe(row["opsi_media"], {}) if "opsi_media" in keys else {}
    media_soal = parse_json_safe(row["media_soal"], None) if "media_soal" in keys else None
    pasangan = parse_json_safe(row["pasangan"], []) if "pasangan" in keys else []
    kunci = parse_json_safe(row["answer"], "") if include_answer else None
    tipe = str(row["type"] or "PG").strip()
    if tipe.upper() == "PG":
        tipe = "PG"
    elif tipe.upper() == "PGK":
        tipe = "PGK"
    elif "JODOH" in tipe.upper():
        tipe = "Menjodohkan"
    elif "ESSAY" in tipe.upper() or "ESAI" in tipe.upper():
        tipe = "Essay"
    obj = {
        "id": row["id"],
        "mataPelajaran": row["subject"],
        "subject": row["subject"],
        "kelas": kelas,
        "kelasKey": kelas_key_of(kelas),
        "nomor_soal": int(row["nomor_soal"] or 1) if "nomor_soal" in keys else 1,
        "bobot": float(row["points"] or 1),
        "points": float(row["points"] or 1),
        "tipe": tipe,
        "type": tipe,
        "teks_soal": row["prompt"],
        "prompt": row["prompt"],
        "media_soal": media_soal,
        "opsi": opsi,
        "opsi_media": opsi_media if isinstance(opsi_media, dict) else {},
        "pasangan": pasangan if include_answer else [],
    }
    if not include_answer and tipe == "Menjodohkan":
        # Strip correctness link by only returning kiri list & shuffled kanan list
        kiri_list = [str(p.get("kiri", "")).strip() for p in pasangan if isinstance(p, dict) and p.get("kiri")]
        kanan_entries = []
        seen = set()
        for idx, p in enumerate(pasangan):
            if not isinstance(p, dict):
                continue
            kanan = str(p.get("kanan", "")).strip()
            if kanan and kanan not in seen:
                seen.add(kanan)
                kanan_entries.append({"text": kanan, "nomor": str(p.get("nomor_kanan") or (len(kanan_entries) + 1))})
        random.shuffle(kanan_entries)
        obj["matching_kiri"] = kiri_list
        obj["matching_kanan"] = kanan_entries
    if include_answer:
        obj["kunci_jawaban"] = kunci
        obj["answer"] = kunci
    return obj


def _ensure_column(c: sqlite3.Connection, table: str, col: str, ddl: str):
    existing = {r["name"] for r in c.execute(f"PRAGMA table_info({table})").fetchall()}
    if col not in existing:
        c.execute(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}")


def init_db():
    with connect() as c:
        c.executescript(
            """
            CREATE TABLE IF NOT EXISTS users(
                id INTEGER PRIMARY KEY,
                username TEXT UNIQUE NOT NULL,
                name TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'siswa',
                roles TEXT NOT NULL DEFAULT '["siswa"]',
                class_name TEXT DEFAULT '',
                kelas TEXT NOT NULL DEFAULT '[]',
                mapel TEXT NOT NULL DEFAULT '[]',
                password_hash TEXT NOT NULL,
                active INTEGER DEFAULT 1,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS sessions(
                token TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL,
                expires_at REAL NOT NULL,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
            );
            CREATE TABLE IF NOT EXISTS settings(
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL DEFAULT '{}',
                updated_at TEXT DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS questions(
                id INTEGER PRIMARY KEY,
                subject TEXT NOT NULL,
                grade TEXT DEFAULT '',
                kelas TEXT NOT NULL DEFAULT '["Umum"]',
                nomor_soal INTEGER NOT NULL DEFAULT 1,
                type TEXT NOT NULL DEFAULT 'PG',
                prompt TEXT NOT NULL,
                media_soal TEXT,
                options TEXT NOT NULL DEFAULT '{}',
                opsi_media TEXT NOT NULL DEFAULT '{}',
                pasangan TEXT NOT NULL DEFAULT '[]',
                answer TEXT NOT NULL DEFAULT '""',
                points REAL DEFAULT 1,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS attempts(
                id INTEGER PRIMARY KEY,
                exam_id INTEGER,
                user_id INTEGER NOT NULL,
                mapel TEXT NOT NULL DEFAULT '',
                kelas TEXT NOT NULL DEFAULT '',
                answers TEXT NOT NULL DEFAULT '{}',
                ragu TEXT NOT NULL DEFAULT '{}',
                question_order TEXT NOT NULL DEFAULT '[]',
                nilai_per_soal TEXT NOT NULL DEFAULT '{}',
                dikoreksi_manual INTEGER DEFAULT 0,
                duration_minutes INTEGER DEFAULT 90,
                score REAL,
                submitted INTEGER DEFAULT 0,
                pelanggaran INTEGER DEFAULT 0,
                status_pelanggaran TEXT DEFAULT 'NORMAL',
                started_at TEXT DEFAULT CURRENT_TIMESTAMP,
                submitted_at TEXT,
                updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
            );
            CREATE TABLE IF NOT EXISTS security_events(
                id INTEGER PRIMARY KEY,
                exam_id INTEGER,
                attempt_id INTEGER,
                user_id INTEGER NOT NULL,
                mapel TEXT DEFAULT '',
                event_type TEXT NOT NULL,
                details TEXT DEFAULT '',
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
            );
            CREATE TABLE IF NOT EXISTS security_violations(
                id INTEGER PRIMARY KEY,
                attempt_id INTEGER,
                user_id INTEGER NOT NULL,
                nama TEXT NOT NULL,
                username TEXT NOT NULL,
                kelas TEXT DEFAULT '',
                mata_pelajaran TEXT DEFAULT '',
                reason TEXT NOT NULL,
                count INTEGER DEFAULT 1,
                status TEXT NOT NULL DEFAULT 'pending',
                resume_token TEXT,
                token_issued_by INTEGER,
                dismissed_by INTEGER,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                token_issued_at TEXT,
                resumed_at TEXT,
                dismissed_at TEXT,
                FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
            );
            """
        )

        # Safe migrations for pre-existing legacy DBs
        _ensure_column(c, "users", "roles", "TEXT NOT NULL DEFAULT '[\"siswa\"]'")
        _ensure_column(c, "users", "kelas", "TEXT NOT NULL DEFAULT '[]'")
        _ensure_column(c, "users", "mapel", "TEXT NOT NULL DEFAULT '[]'")

        _ensure_column(c, "questions", "kelas", "TEXT NOT NULL DEFAULT '[\"Umum\"]'")
        _ensure_column(c, "questions", "nomor_soal", "INTEGER NOT NULL DEFAULT 1")
        _ensure_column(c, "questions", "media_soal", "TEXT")
        _ensure_column(c, "questions", "opsi_media", "TEXT NOT NULL DEFAULT '{}'")
        _ensure_column(c, "questions", "pasangan", "TEXT NOT NULL DEFAULT '[]'")
        _ensure_column(c, "questions", "created_at", "TEXT DEFAULT CURRENT_TIMESTAMP")
        _ensure_column(c, "questions", "updated_at", "TEXT DEFAULT CURRENT_TIMESTAMP")

        _ensure_column(c, "attempts", "mapel", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(c, "attempts", "kelas", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(c, "attempts", "ragu", "TEXT NOT NULL DEFAULT '{}'")
        _ensure_column(c, "attempts", "question_order", "TEXT NOT NULL DEFAULT '[]'")
        _ensure_column(c, "attempts", "nilai_per_soal", "TEXT NOT NULL DEFAULT '{}'")
        _ensure_column(c, "attempts", "dikoreksi_manual", "INTEGER DEFAULT 0")
        _ensure_column(c, "attempts", "duration_minutes", "INTEGER DEFAULT 90")
        _ensure_column(c, "attempts", "pelanggaran", "INTEGER DEFAULT 0")
        _ensure_column(c, "attempts", "status_pelanggaran", "TEXT DEFAULT 'NORMAL'")
        _ensure_column(c, "attempts", "updated_at", "TEXT DEFAULT CURRENT_TIMESTAMP")

        _ensure_column(c, "security_events", "attempt_id", "INTEGER")
        _ensure_column(c, "security_events", "mapel", "TEXT DEFAULT ''")

        # Sync legacy role/class_name fields if roles/kelas are empty
        for row in c.execute("SELECT id, role, roles, class_name, kelas FROM users").fetchall():
            r_list = parse_json_safe(row["roles"], [])
            if not r_list:
                c.execute("UPDATE users SET roles=? WHERE id=?", (json.dumps([row["role"] or "siswa"]), row["id"]))
            k_list = parse_json_safe(row["kelas"], [])
            if not k_list and row["class_name"]:
                c.execute("UPDATE users SET kelas=? WHERE id=?", (json.dumps([row["class_name"]]), row["id"]))

        for row in c.execute("SELECT id, grade, kelas FROM questions").fetchall():
            k_list = parse_json_safe(row["kelas"], [])
            if (not k_list or k_list == ["Umum"]) and row["grade"]:
                c.execute("UPDATE questions SET kelas=? WHERE id=?", (json.dumps(normalize_list(row["grade"])), row["id"]))

        c.executescript(
            """
            CREATE INDEX IF NOT EXISTS idx_questions_subject ON questions(subject);
            CREATE INDEX IF NOT EXISTS idx_attempts_user_mapel ON attempts(user_id, mapel, kelas);
            CREATE INDEX IF NOT EXISTS idx_attempts_submitted ON attempts(submitted);
            CREATE INDEX IF NOT EXISTS idx_security_violations_status ON security_violations(status);
            CREATE INDEX IF NOT EXISTS idx_security_events_user ON security_events(user_id, created_at);
            CREATE INDEX IF NOT EXISTS idx_sessions_expires ON sessions(expires_at);
            """
        )

        # Default admin account
        if not c.execute("SELECT 1 FROM users WHERE LOWER(username)='admin'").fetchone():
            c.execute(
                "INSERT INTO users(username,name,role,roles,class_name,kelas,mapel,password_hash) VALUES(?,?,?,?,?,?,?,?)",
                ("admin", "Administrator CBT", "admin", json.dumps(["admin"]), "", "[]", "[]", hash_pw("admin123")),
            )

        # Default settings docs
        defaults = {
            "status_registrasi": {"siswa_aktif": True, "guru_aktif": True},
            "data_akademik": {"list_mapel": [], "list_kelas": []},
            "jadwal_ujian": {},
            "waktu_ujian": {},
            "token_ujian": {},
            "acak_soal": {},
        }
        for k, v in defaults.items():
            if not c.execute("SELECT 1 FROM settings WHERE key=?", (k,)).fetchone():
                set_setting(c, k, v)
        c.commit()

    with connect() as c:
        c.execute("PRAGMA journal_mode=WAL")


# ---------------------------------------------------------------------------
# SCORING & IMPORT/EXPORT HELPERS
# ---------------------------------------------------------------------------
def _norm_ans(val) -> str:
    if isinstance(val, list):
        return "|".join(sorted(_norm_ans(v) for v in val))
    if isinstance(val, dict):
        return json.dumps({str(k): str(val[k]).strip().upper() for k in sorted(val.keys())}, ensure_ascii=False)
    return re.sub(r"\s+", " ", str(val or "").strip()).upper()


def score_question(q: dict, ans) -> float:
    bobot = max(0.0, float(q.get("bobot") or 1))
    tipe = str(q.get("tipe") or "PG").upper()
    if tipe == "PG":
        kunci = str(q.get("kunci_jawaban") or "").strip().upper()
        if not kunci:
            return 0.0
        return bobot if str(ans or "").strip().upper() == kunci else 0.0
    if tipe == "PGK":
        kunci_list = normalize_list(q.get("kunci_jawaban"))
        ans_list = normalize_list(ans)
        if not kunci_list:
            return 0.0
        return bobot if sorted(k.upper() for k in kunci_list) == sorted(a.upper() for a in ans_list) else 0.0
    if tipe == "MENJODOHKAN":
        pasangan = q.get("pasangan") or []
        if not isinstance(pasangan, list) or not pasangan:
            return 0.0
        ans_obj = ans if isinstance(ans, dict) else {}
        correct = 0
        for p in pasangan:
            if not isinstance(p, dict):
                continue
            kiri = str(p.get("kiri", "")).strip()
            kanan = str(p.get("kanan", "")).strip()
            if kiri and str(ans_obj.get(kiri, "")).strip() == kanan:
                correct += 1
        return round((correct / len(pasangan)) * bobot, 4)
    # Essay: default 0 unless manually graded (or exact match if short key matches)
    kunci = str(q.get("kunci_jawaban") or "").strip()
    if kunci and ans is not None and str(ans).strip() != "":
        if _norm_ans(ans) == _norm_ans(kunci):
            return bobot
    return 0.0


def compute_attempt_scores(questions: list[dict], answers: dict, manual_map: dict | None = None) -> tuple[float, dict]:
    manual_map = manual_map or {}
    total_bobot = 0.0
    obtained = 0.0
    per_soal = {}
    for q in questions:
        qid = str(q["id"])
        bobot = max(0.0, float(q.get("bobot") or 1))
        total_bobot += bobot
        if qid in manual_map and manual_map[qid] is not None and manual_map[qid] != "":
            s = min(bobot, max(0.0, float(manual_map[qid])))
        else:
            s = score_question(q, answers.get(qid))
        per_soal[qid] = round(s, 2)
        obtained += s
    final = round((obtained / total_bobot) * 100, 2) if total_bobot > 0 else 0.0
    return final, per_soal


def parse_doc_text_to_rows(text: str) -> list[dict]:
    """Port of online parseDocTextToJSON for Word (.docx) import."""
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    rows = []
    current_tipe = "PG"
    current_soal = None
    counter = {"PG": 1, "PGK": 1, "Menjodohkan": 1, "Essay": 1}

    for line in lines:
        if re.match(r"^[A-Z]\.\s*(Pilihan Ganda Kompleks|PGK)", line, re.I):
            current_tipe = "PGK"
            continue
        if re.match(r"^[A-Z]\.\s*(Pilihan Ganda|PG)", line, re.I):
            current_tipe = "PG"
            continue
        if re.match(r"^[A-Z]\.\s*(Esai|Essay|Uraian)", line, re.I):
            current_tipe = "Essay"
            continue
        if re.match(r"^[A-Z]\.\s*(Menjodohkan|Jodohkan)", line, re.I):
            current_tipe = "Menjodohkan"
            continue

        q_match = re.match(r"^(\d+)\.\s*(.*)", line)
        if q_match:
            if current_soal:
                rows.append(current_soal)
            default_bobot = 5 if current_tipe == "Essay" else (4 if current_tipe == "Menjodohkan" else (2 if current_tipe == "PGK" else 1))
            current_soal = {
                EXCEL_HEADERS[0]: current_tipe,
                EXCEL_HEADERS[1]: counter[current_tipe],
                EXCEL_HEADERS[2]: default_bobot,
                EXCEL_HEADERS[3]: q_match.group(2),
                EXCEL_HEADERS[15]: "",
            }
            counter[current_tipe] += 1
            continue

        opt_match = re.match(r"^-?\s*([A-Ea-e])\.\s*(.*)", line)
        if opt_match and current_soal and current_soal[EXCEL_HEADERS[0]] in ("PG", "PGK"):
            current_soal[f"Opsi {opt_match.group(1).upper()}"] = opt_match.group(2)
            continue

        kunci_match = re.match(r"^(?:Kunci|Jawaban|Kunci Jawaban)\s*:\s*(.*)", line, re.I)
        if kunci_match and current_soal:
            val = kunci_match.group(1).strip()
            if current_tipe in ("PG", "PGK"):
                val = val.upper()
            current_soal[EXCEL_HEADERS[15]] = val
            continue

        if current_soal:
            has_opts = current_soal.get("Opsi A") or current_soal.get("Opsi B")
            if not has_opts:
                current_soal[EXCEL_HEADERS[3]] += "\n" + line
            else:
                for opt in ("E", "D", "C", "B", "A"):
                    if f"Opsi {opt}" in current_soal:
                        current_soal[f"Opsi {opt}"] += "\n" + line
                        break

    if current_soal:
        rows.append(current_soal)
    return rows


def detect_media_type(url: str) -> str:
    low = (url or "").lower()
    if re.search(r"\.(mp4|webm|ogg|mov)(\?|$)", low) or "youtube.com" in low or "youtu.be" in low:
        return "video"
    if re.search(r"\.(mp3|wav|m4a)(\?|$)", low):
        return "audio"
    return "image"


def question_to_excel_row(q: dict, idx: int) -> list:
    tipe = q.get("tipe", "PG")
    opsi = q.get("opsi") or {}
    media = q.get("media_soal")
    media_url = media.get("url", "") if isinstance(media, dict) else (media or "")
    opsi_media = q.get("opsi_media") or {}
    template_opsi = {k: str(opsi.get(k, "") or "") for k in ("A", "B", "C", "D", "E")}
    if tipe == "Menjodohkan" and isinstance(q.get("pasangan"), list):
        for i, p in enumerate(q["pasangan"]):
            n = int(p.get("nomor_kanan") or (i + 1)) if str(p.get("nomor_kanan", "")).isdigit() else (i + 1)
            if 1 <= n <= 5:
                template_opsi[chr(64 + n)] = str(p.get("kanan", "")).strip()
    kunci = ""
    if tipe == "Menjodohkan" and isinstance(q.get("pasangan"), list):
        parts = []
        for p in q["pasangan"]:
            kiri = str(p.get("kiri", "")).strip()
            kanan = str(p.get("kanan", "")).strip()
            if kiri or kanan:
                nk = str(p.get("nomor_kanan", "")).strip() or kanan
                parts.append(f"{kiri}={nk}")
        kunci = "; ".join(parts)
    elif isinstance(q.get("kunci_jawaban"), list):
        kunci = ",".join(str(x) for x in q["kunci_jawaban"])
    else:
        kunci = str(q.get("kunci_jawaban") or "")

    def om_url(k: str) -> str:
        m = opsi_media.get(k)
        return m.get("url", "") if isinstance(m, dict) else (str(m) if m else "")

    return [
        tipe,
        int(q.get("nomor_soal") or (idx + 1)),
        float(q.get("bobot") or 1),
        str(q.get("teks_soal") or ""),
        media_url,
        template_opsi["A"], om_url("A"),
        template_opsi["B"], om_url("B"),
        template_opsi["C"], om_url("C"),
        template_opsi["D"], om_url("D"),
        template_opsi["E"], om_url("E"),
        kunci,
    ]


def build_questions_xlsx(questions: list[dict], summary_title: str) -> bytes:
    rows = [EXCEL_HEADERS]
    styles = [[1] * len(EXCEL_HEADERS)]
    heights = {1: 48}
    counts = {"PG": 0, "PGK": 0, "Menjodohkan": 0, "Essay": 0}
    bobots = {"PG": 0.0, "PGK": 0.0, "Menjodohkan": 0.0, "Essay": 0.0}

    type_style_map = {
        "PG": (5, 6),
        "PGK": (7, 8),
        "Menjodohkan": (9, 10),
        "Essay": (11, 12),
    }

    for idx, q in enumerate(questions):
        r = question_to_excel_row(q, idx)
        rows.append(r)
        t = q.get("tipe", "PG")
        if t in counts:
            counts[t] += 1
            bobots[t] += float(q.get("bobot") or 1)
        left_s, ctr_s = type_style_map.get(t, (2, 3))
        row_s = [ctr_s if c_idx in (0, 1, 2) else left_s for c_idx in range(len(EXCEL_HEADERS))]
        styles.append(row_s)
        heights[idx + 2] = 60 if t == "Essay" else (48 if t == "Menjodohkan" else 36)

    total_q = len(questions)
    total_b = sum(float(q.get("bobot") or 1) for q in questions)
    sum_rows = [
        [summary_title, "", "", ""],
        ["Tipe Soal", "Jumlah", "Total Bobot", "Persentase"],
    ]
    sum_styles = [
        [4, 4, 4, 4],
        [1, 1, 1, 1],
    ]
    for t in ("PG", "PGK", "Menjodohkan", "Essay"):
        pct = f"{round((bobots[t] / total_b) * 100, 1)}%" if total_b > 0 else "0%"
        sum_rows.append([t, counts[t], round(bobots[t], 2), pct])
        sum_styles.append([3, 3, 3, 3])
    sum_rows.append(["TOTAL", total_q, round(total_b, 2), "100%"])
    sum_styles.append([13, 13, 13, 13])

    return write_xlsx_bytes([
        {
            "name": "Template Soal",
            "rows": rows,
            "widths": [16, 12, 12, 48, 28, 30, 26, 30, 26, 30, 26, 30, 26, 30, 26, 42],
            "styles": styles,
            "heights": heights,
            "freeze_top": True,
        },
        {
            "name": "Ringkasan",
            "rows": sum_rows,
            "widths": [22, 14, 16, 16],
            "styles": sum_styles,
            "heights": {1: 30, 2: 26},
            "merges": ["A1:D1"],
        },
    ])


def normalize_question_order(c: sqlite3.Connection, mapel: str, target_key: str):
    rows = c.execute("SELECT id, kelas, nomor_soal, updated_at, created_at FROM questions WHERE subject=?", (mapel,)).fetchall()
    matched = []
    for r in rows:
        k_list = parse_json_safe(r["kelas"], ["Umum"])
        if kelas_key_of(k_list) == target_key:
            matched.append(dict(r))
    matched.sort(key=lambda x: (int(x["nomor_soal"] or 0), str(x["updated_at"] or x["created_at"] or ""), x["id"]))
    for idx, item in enumerate(matched, start=1):
        if int(item["nomor_soal"] or 0) != idx:
            c.execute("UPDATE questions SET nomor_soal=? WHERE id=?", (idx, item["id"]))


def fetch_questions_for_exam(c: sqlite3.Connection, mapel: str, kelas: str) -> list[dict]:
    rows = c.execute("SELECT * FROM questions WHERE subject=?", (mapel,)).fetchall()
    out = []
    for r in rows:
        k_list = parse_json_safe(r["kelas"], ["Umum"])
        if not k_list or "Umum" in k_list or kelas in k_list:
            out.append(serialize_question(r, include_answer=True))
    out.sort(key=lambda x: (int(x["nomor_soal"] or 0), x["id"]))
    return out


# ---------------------------------------------------------------------------
# RATE LIMIT & HTTP SERVER
# ---------------------------------------------------------------------------
def login_blocked(key: str, limit: int, window: int) -> bool:
    now = time.time()
    with LOGIN_LOCK:
        q = LOGIN_FAILURES[key]
        while q and now - q[0] > window:
            q.popleft()
        return len(q) >= limit


def record_login_failure(key: str, limit: int, window: int):
    now = time.time()
    with LOGIN_LOCK:
        q = LOGIN_FAILURES[key]
        while q and now - q[0] > window:
            q.popleft()
        q.append(now)


def load_session_user(sid: str) -> dict | None:
    if not sid:
        return None
    now = time.time()
    with SESSIONS_LOCK:
        cached = SESSIONS_CACHE.get(sid)
        if cached and cached["_expires"] > now:
            cached["_expires"] = now + SESSION_TTL
            return {k: v for k, v in cached.items() if not k.startswith("_")}
        if cached:
            SESSIONS_CACHE.pop(sid, None)
    with connect() as c:
        row = c.execute(
            """
            SELECT u.* FROM sessions s
            JOIN users u ON u.id = s.user_id
            WHERE s.token=? AND s.expires_at>? AND u.active=1
            """,
            (sid, now),
        ).fetchone()
        if not row:
            c.execute("DELETE FROM sessions WHERE token=?", (sid,))
            return None
        new_exp = now + SESSION_TTL
        c.execute("UPDATE sessions SET expires_at=? WHERE token=?", (new_exp, sid))
        u = serialize_user(row)
    with SESSIONS_LOCK:
        SESSIONS_CACHE[sid] = {**u, "_expires": new_exp}
    return u


def create_session(c: sqlite3.Connection, u: dict) -> str:
    sid = secrets.token_urlsafe(32)
    exp = time.time() + SESSION_TTL
    c.execute("INSERT INTO sessions(token,user_id,expires_at) VALUES(?,?,?)", (sid, u["id"], exp))
    with SESSIONS_LOCK:
        SESSIONS_CACHE[sid] = {**u, "_expires": exp}
    return sid


def destroy_session(sid: str):
    if not sid:
        return
    with SESSIONS_LOCK:
        SESSIONS_CACHE.pop(sid, None)
    with connect() as c:
        c.execute("DELETE FROM sessions WHERE token=?", (sid,))


def invalidate_user_cache(uid: int):
    with SESSIONS_LOCK:
        stale = [k for k, v in SESSIONS_CACHE.items() if v.get("id") == uid]
        for k in stale:
            SESSIONS_CACHE.pop(k, None)


class BoundedThreadingHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    request_queue_size = 512

    def __init__(self, address, handler, max_workers: int = 256):
        self._slots = threading.BoundedSemaphore(max_workers)
        super().__init__(address, handler)

    def process_request(self, request, client_address):
        self._slots.acquire()
        try:
            super().process_request(request, client_address)
        except Exception:
            self._slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._slots.release()


# ---------------------------------------------------------------------------
# REQUEST HANDLER
# ---------------------------------------------------------------------------
class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send_bytes(self, code: int, data: bytes, content_type: str, headers: dict | None = None):
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def send_json(self, code: int, obj, headers: dict | None = None):
        raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_bytes(code, raw, "application/json; charset=utf-8", headers)

    def send_download(self, data: bytes, filename: str, content_type: str):
        safe_fn = re.sub(r"[^a-zA-Z0-9._\- ]+", "_", filename).strip() or "download"
        self.send_bytes(
            200,
            data,
            content_type,
            {"Content-Disposition": f'attachment; filename="{safe_fn}"; filename*=UTF-8\'\'{quote(safe_fn)}'},
        )

    def raw_body(self, max_bytes: int = 26_000_000) -> bytes:
        n = int(self.headers.get("Content-Length", 0))
        if n > max_bytes:
            raise ValueError(f"Ukuran file/data terlalu besar (maks. {max_bytes // 1_000_000} MB).")
        return self.rfile.read(n) if n > 0 else b""

    def json_body(self) -> dict:
        raw = self.raw_body(10_000_000)
        return json.loads(raw.decode("utf-8") or "{}")

    def session_id(self) -> str:
        cookie = SimpleCookie()
        try:
            cookie.load(self.headers.get("Cookie", ""))
        except Exception:
            pass
        morsel = cookie.get("cbt_session")
        sid = morsel.value if morsel else ""
        return sid or self.headers.get("X-CBT-Session", "").strip()

    def current_user(self) -> dict | None:
        return load_session_user(self.session_id())

    def require(self, role: str | None = None) -> dict | None:
        u = self.current_user()
        if not u:
            self.send_json(401, {"error": "Sesi login telah berakhir. Silakan login kembali."})
            return None
        if role == "admin" and not is_admin(u):
            self.send_json(403, {"error": "Akses khusus Administrator."})
            return None
        if role == "staff" and not is_staff(u):
            self.send_json(403, {"error": "Akses khusus Guru / Administrator."})
            return None
        if role == "siswa" and "siswa" not in user_roles(u):
            self.send_json(403, {"error": "Fitur ini khusus akun Siswa."})
            return None
        return u

    def _can_manage_mapel(self, u: dict, mapel: str) -> bool:
        if is_admin(u):
            return True
        if is_guru(u):
            return mapel in (u.get("mapel") or [])
        return False

    # ------------------------------------------------------------------ GET
    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)
        try:
            # --- Uploaded media files ---
            if path.startswith("/uploads/"):
                fname = Path(path[len("/uploads/"):]).name
                target = (UPLOADS / fname).resolve()
                if not target.is_relative_to(UPLOADS.resolve()) or not target.is_file():
                    self.send_error(404)
                    return
                typ = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
                data = target.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", typ)
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "public, max-age=86400")
                self.end_headers()
                self.wfile.write(data)
                return

            # --- Public endpoints ---
            if path == "/api/me":
                u = self.current_user()
                return self.send_json(200, {"user": u})

            if path == "/api/public/master":
                with connect() as c:
                    reg = get_setting(c, "status_registrasi", {"siswa_aktif": True, "guru_aktif": True})
                    akad = get_setting(c, "data_akademik", {"list_mapel": [], "list_kelas": []})
                return self.send_json(200, {"status_registrasi": reg, "data_akademik": akad})

            if path.startswith("/api/templates/users/"):
                role = path.rsplit("/", 1)[1].lower()
                if role == "guru":
                    headers = ["Nama Lengkap", "ID Guru", "Password", "Mata Pelajaran (Pisahkan koma)", "Kelas Ajar (Pisahkan koma)"]
                    rows = [headers, ["Pak Guru Budi", "E24H6-223", "password123", "Informatika, Jaringan", "X-1, X-2, XI-1"]]
                    widths = [26, 16, 16, 36, 30]
                    fn = "Template_Registrasi_Guru.xlsx"
                else:
                    headers = ["Nama Lengkap", "NIS", "Password", "Kelas"]
                    rows = [
                        headers,
                        ["Ahmad Fulan", "1029384756", "password123", "X-1"],
                        ["Budi Santoso", "1029384757", "password123", "X-2"],
                    ]
                    widths = [26, 18, 16, 16]
                    fn = "Template_Registrasi_Siswa.xlsx"
                xlsx = write_xlsx_bytes([{"name": "Data Registrasi", "rows": rows, "widths": widths, "freeze_top": True}])
                return self.send_download(xlsx, fn, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

            if path == "/api/templates/questions/excel":
                samples = [
                    {
                        "tipe": "PG", "nomor_soal": 1, "bobot": 2,
                        "teks_soal": "Contoh pertanyaan pilihan ganda.",
                        "opsi": {"A": "Pilihan A", "B": "Pilihan B", "C": "Pilihan C", "D": "Pilihan D", "E": "Pilihan E"},
                        "kunci_jawaban": "A",
                    },
                    {
                        "tipe": "PGK", "nomor_soal": 2, "bobot": 4,
                        "teks_soal": "Contoh pertanyaan pilihan ganda kompleks. Pilih semua jawaban yang benar.",
                        "opsi": {"A": "Pernyataan A", "B": "Pernyataan B", "C": "Pernyataan C", "D": "Pernyataan D", "E": "Pernyataan E"},
                        "kunci_jawaban": ["A", "C"],
                    },
                    {
                        "tipe": "Menjodohkan", "nomor_soal": 3, "bobot": 8,
                        "teks_soal": "Contoh soal menjodohkan. Tulis pasangan pada kolom kunci dengan format A=1; B=2.",
                        "pasangan": [
                            {"kiri": "A", "kanan": "Definisi 1", "nomor_kanan": "1"},
                            {"kiri": "B", "kanan": "Definisi 2", "nomor_kanan": "2"},
                            {"kiri": "C", "kanan": "Definisi 3", "nomor_kanan": "3"},
                            {"kiri": "D", "kanan": "Definisi 4", "nomor_kanan": "4"},
                        ],
                    },
                    {
                        "tipe": "Essay", "nomor_soal": 4, "bobot": 12,
                        "teks_soal": "Contoh pertanyaan essay. Jelaskan jawaban Anda secara lengkap dan sistematis.",
                        "kunci_jawaban": "Contoh jawaban / pedoman penilaian essay.",
                    },
                ]
                return self.send_download(
                    build_questions_xlsx(samples, "RINGKASAN TEMPLATE SOAL CBT"),
                    "Template_Soal_CBT.xlsx",
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                )

            if path == "/api/templates/questions/word":
                html = (
                    "\ufeff<html xmlns:o='urn:schemas-microsoft-com:office:office' "
                    "xmlns:w='urn:schemas-microsoft-com:office:word' xmlns='http://www.w3.org/TR/REC-html40'>"
                    "<head><meta charset='utf-8'><title>Template Soal CBT</title></head><body>"
                    "<h2>FORMAT PENULISAN SOAL CBT (DIBACA OLEH SISTEM)</h2>"
                    "<p><b>PENTING:</b> Jangan mengubah teks judul bagian seperti \"A. Pilihan Ganda\", "
                    "\"B. Pilihan Ganda Kompleks\", dll. Sistem membaca judul tersebut untuk menentukan tipe soal. "
                    "Gunakan format \"Kunci Jawaban: \" untuk mendefinisikan kunci.</p><br>"
                    "<h2>A. Pilihan Ganda</h2>"
                    "<p>1. Siapa presiden pertama Republik Indonesia?</p>"
                    "<p>A. Soeharto</p><p>B. B.J. Habibie</p><p>C. Soekarno</p><p>D. Joko Widodo</p><p>E. Susilo Bambang Yudhoyono</p>"
                    "<p>Kunci Jawaban: C</p><br>"
                    "<h2>B. Pilihan Ganda Kompleks</h2>"
                    "<p>1. Manakah dari perangkat berikut yang merupakan perangkat keras komputer?</p>"
                    "<p>A. Monitor</p><p>B. Sistem Operasi Windows</p><p>C. Keyboard</p><p>D. Microsoft Word</p><p>E. Mouse</p>"
                    "<p>Kunci Jawaban: A, C, E</p><br>"
                    "<h2>C. Menjodohkan</h2>"
                    "<p>1. Pasangkan ibu kota berikut dengan negaranya yang tepat!</p>"
                    "<p>Kunci Jawaban: Jakarta=Indonesia; Tokyo=Jepang; Paris=Prancis</p><br>"
                    "<h2>D. Essay</h2>"
                    "<p>1. Jelaskan secara singkat proses terjadinya fotosintesis pada tumbuhan!</p>"
                    "<p>Kunci Jawaban: Tumbuhan mengubah sinar matahari, air, dan karbon dioksida menjadi glukosa dan oksigen.</p>"
                    "</body></html>"
                )
                return self.send_download(html.encode("utf-8"), "Template_Soal_CBT.doc", "application/msword")

            # --- Master data ---
            if path == "/api/master":
                u = self.require()
                if not u:
                    return
                with connect() as c:
                    reg = get_setting(c, "status_registrasi", {"siswa_aktif": True, "guru_aktif": True})
                    akad = get_setting(c, "data_akademik", {"list_mapel": [], "list_kelas": []})
                return self.send_json(200, {"status_registrasi": reg, "data_akademik": akad})

            # --- Users (Admin) ---
            if path == "/api/users":
                if not self.require("admin"):
                    return
                with connect() as c:
                    rows = c.execute("SELECT * FROM users ORDER BY name").fetchall()
                return self.send_json(200, [serialize_user(r) for r in rows])

            if path == "/api/export/users":
                if not self.require("admin"):
                    return
                mode = (qs.get("mode", ["simple"])[0] or "simple").lower()
                with connect() as c:
                    rows = [serialize_user(r) for r in c.execute("SELECT * FROM users ORDER BY name").fetchall()]
                if mode == "full":
                    headers = ["Nama Lengkap", "Username / NIS / ID Guru", "Role", "Kelas", "Mata Pelajaran", "ID", "Status"]
                    x_rows = [headers]
                    for u in rows:
                        x_rows.append([
                            u["nama"], u["username"], ", ".join(u["role"]),
                            ", ".join(u["kelas"]), ", ".join(u["mapel"]),
                            u["id"], "Aktif" if u["active"] else "Nonaktif",
                        ])
                    info_rows = [
                        ["CBT-SMAICH - DATA AKUN", ""],
                        ["Jumlah Akun", len(rows)],
                        ["Waktu Download", datetime.datetime.now().strftime("%d/%m/%Y %H:%M:%S")],
                        ["Keamanan", "Password tidak disertakan (disimpan dalam bentuk hash scrypt)."],
                    ]
                    xlsx = write_xlsx_bytes([
                        {"name": "Semua Akun", "rows": x_rows, "widths": [28, 24, 20, 22, 34, 10, 12], "freeze_top": True},
                        {"name": "Informasi", "rows": info_rows, "widths": [22, 72]},
                    ])
                    fn = f"CBT-SMAICH-Semua-Akun-{datetime.datetime.now().strftime('%Y-%m-%d_%H-%M-%S')}.xlsx"
                else:
                    headers = ["Nama", "Username", "Role", "Kelas", "Mata Pelajaran"]
                    x_rows = [headers]
                    for u in rows:
                        x_rows.append([u["nama"], u["username"], ", ".join(u["role"]), ", ".join(u["kelas"]) or "-", ", ".join(u["mapel"]) or "-"])
                    xlsx = write_xlsx_bytes([{"name": "Daftar Pengguna", "rows": x_rows, "widths": [28, 22, 18, 22, 30], "freeze_top": True}])
                    fn = "Daftar_Pengguna_SMAICH.xlsx"
                return self.send_download(xlsx, fn, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

            # --- Questions summary & list ---
            if path == "/api/questions/summary":
                u = self.require("staff")
                if not u:
                    return
                with connect() as c:
                    rows = c.execute("SELECT id, subject, kelas, type FROM questions").fetchall()
                    jadwal_data = get_setting(c, "jadwal_ujian", {}) or {}
                    waktu_data = get_setting(c, "waktu_ujian", {}) or {}
                    token_data = get_setting(c, "token_ujian", {}) or {}
                    acak_data = get_setting(c, "acak_soal", {}) or {}
                groups: dict[str, dict] = {}
                for r in rows:
                    mapel = r["subject"]
                    if not self._can_manage_mapel(u, mapel):
                        continue
                    k_list = parse_json_safe(r["kelas"], ["Umum"])
                    k_key = kelas_key_of(k_list)
                    gid = f"{mapel}|||{k_key}"
                    if gid not in groups:
                        main_class = k_list[0] if k_list else ""
                        jkey = f"{mapel}_{main_class}" if main_class else ""
                        t_raw = token_data.get(f"token_{jkey}") if jkey else None
                        t_code = (t_raw.get("code", "") if isinstance(t_raw, dict) else str(t_raw or "")) if t_raw else ""
                        groups[gid] = {
                            "mapel": mapel,
                            "classes": sorted({str(x).strip() for x in k_list if str(x).strip()}),
                            "kelasKey": k_key,
                            "count": 0,
                            "jadwal": jadwal_data.get(jkey, "") if jkey else "",
                            "durasi": waktu_data.get(jkey, "") if jkey else "",
                            "token": t_code,
                            "acak": bool(acak_data.get(jkey, False)) if jkey else False,
                        }
                    groups[gid]["count"] += 1
                summary = sorted(groups.values(), key=lambda x: (x["mapel"].lower(), x["kelasKey"].lower()))
                return self.send_json(200, {"summary": summary, "total_questions": sum(g["count"] for g in summary)})

            if path == "/api/questions":
                u = self.require("staff")
                if not u:
                    return
                f_mapel = (qs.get("mapel", [""])[0] or "").strip()
                f_kelas_key = (qs.get("kelas_key", [""])[0] or "").strip()
                with connect() as c:
                    if f_mapel:
                        rows = c.execute("SELECT * FROM questions WHERE subject=?", (f_mapel,)).fetchall()
                    else:
                        rows = c.execute("SELECT * FROM questions").fetchall()
                out = []
                for r in rows:
                    if not self._can_manage_mapel(u, r["subject"]):
                        continue
                    sq = serialize_question(r, include_answer=True)
                    if f_kelas_key and sq["kelasKey"] != f_kelas_key:
                        continue
                    out.append(sq)
                out.sort(key=lambda x: (x["mataPelajaran"].lower(), x["kelasKey"].lower(), int(x["nomor_soal"] or 0), x["id"]))
                return self.send_json(200, out)

            if path == "/api/export/questions":
                u = self.require("staff")
                if not u:
                    return
                f_mapel = (qs.get("mapel", [""])[0] or "").strip()
                f_kelas_key = (qs.get("kelas_key", [""])[0] or "").strip()
                if not f_mapel and not is_admin(u):
                    return self.send_json(403, {"error": "Download seluruh bank soal khusus Administrator."})
                if f_mapel and not self._can_manage_mapel(u, f_mapel):
                    return self.send_json(403, {"error": "Anda tidak memiliki akses untuk mapel ini."})
                with connect() as c:
                    rows = c.execute("SELECT * FROM questions WHERE subject=?", (f_mapel,)).fetchall() if f_mapel else c.execute("SELECT * FROM questions").fetchall()
                out = []
                for r in rows:
                    sq = serialize_question(r, include_answer=True)
                    if f_kelas_key and sq["kelasKey"] != f_kelas_key:
                        continue
                    out.append(sq)
                out.sort(key=lambda x: (x["mataPelajaran"].lower(), x["kelasKey"].lower(), int(x["nomor_soal"] or 0), x["id"]))
                if f_mapel:
                    title = f"BANK SOAL {f_mapel} - {f_kelas_key or 'Semua'}"
                    safe_m = re.sub(r"[^a-zA-Z0-9\-_]+", "_", f_mapel)
                    safe_k = re.sub(r"[^a-zA-Z0-9\-_]+", "_", f_kelas_key or "Semua")
                    fn = f"Bank_Soal_{safe_m}_{safe_k}.xlsx"
                else:
                    title = "RINGKASAN BANK SOAL SMAICH - SELURUH MAPEL"
                    fn = "Bank_Soal_SMAICH_Seluruh_Mapel.xlsx"
                return self.send_download(
                    build_questions_xlsx(out, title),
                    fn,
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                )

            # --- Attempt config (check schedule/token requirement before starting) ---
            if path == "/api/attempt/config":
                u = self.require()
                if not u:
                    return
                mapel = (qs.get("mapel", [""])[0] or "").strip()
                kelas = (qs.get("kelas", [""])[0] or "").strip()
                with connect() as c:
                    akad = get_setting(c, "data_akademik", {"list_mapel": [], "list_kelas": []}) or {}
                    jadwal_data = get_setting(c, "jadwal_ujian", {}) or {}
                    waktu_data = get_setting(c, "waktu_ujian", {}) or {}
                    token_data = get_setting(c, "token_ujian", {}) or {}
                    acak_data = get_setting(c, "acak_soal", {}) or {}
                    # Also ensure any mapel/kelas present in bank_soal appear in dropdowns
                    q_rows = c.execute("SELECT DISTINCT subject, kelas FROM questions").fetchall()
                    extra_m = set(akad.get("list_mapel", []))
                    extra_k = set(akad.get("list_kelas", []))
                    for qr in q_rows:
                        if qr["subject"]:
                            extra_m.add(qr["subject"])
                        for k in parse_json_safe(qr["kelas"], []):
                            if k and k != "Umum":
                                extra_k.add(k)
                    list_mapel = sorted(extra_m, key=lambda x: x.lower())
                    list_kelas = sorted(extra_k, key=lambda x: [int(p) if p.isdigit() else p.lower() for p in re.split(r"(\d+)", x)])
                jkey = f"{mapel}_{kelas}" if (mapel and kelas) else ""
                t_raw = token_data.get(f"token_{jkey}") if jkey else None
                t_code = (t_raw.get("code", "") if isinstance(t_raw, dict) else str(t_raw or "")) if t_raw else ""
                return self.send_json(200, {
                    "list_mapel": list_mapel,
                    "list_kelas": list_kelas,
                    "token_required": bool(t_code and t_code.strip()),
                    "jadwal": jadwal_data.get(jkey, "") if jkey else "",
                    "durasi": int(waktu_data.get(jkey) or 90) if jkey else 90,
                    "acak": bool(acak_data.get(jkey, False)) if jkey else False,
                })

            # --- Security Violations (Proctor polling & student polling) ---
            if path == "/api/security/violations":
                u = self.require("staff")
                if not u:
                    return
                with connect() as c:
                    rows = c.execute(
                        "SELECT * FROM security_violations WHERE status IN ('pending','ready') ORDER BY id DESC LIMIT 100"
                    ).fetchall()
                    alerts = []
                    for r in rows:
                        if not is_admin(u) and r["mata_pelajaran"] not in (u.get("mapel") or []):
                            continue
                        status = r["status"]
                        rt = r["resume_token"]
                        if status == "pending" and not rt:
                            rt = str(random.randint(100000, 999999))
                            status = "ready"
                            c.execute(
                                "UPDATE security_violations SET resume_token=?, status='ready', token_issued_at=?, token_issued_by=? WHERE id=?",
                                (rt, now_iso(), u["id"], r["id"]),
                            )
                        alerts.append({
                            "id": r["id"],
                            "attempt_id": r["attempt_id"],
                            "user_id": r["user_id"],
                            "nama": r["nama"],
                            "username": r["username"],
                            "kelas": r["kelas"],
                            "mataPelajaran": r["mata_pelajaran"],
                            "reason": r["reason"],
                            "count": r["count"],
                            "status": status,
                            "resumeToken": rt,
                            "createdAt": r["created_at"],
                        })
                return self.send_json(200, alerts)

            if path.startswith("/api/security/violations/"):
                u = self.require()
                if not u:
                    return
                vid = int(path.split("/")[4])
                with connect() as c:
                    r = c.execute("SELECT * FROM security_violations WHERE id=?", (vid,)).fetchone()
                if not r:
                    return self.send_json(404, {"error": "Data pelanggaran tidak ditemukan."})
                if not is_staff(u) and r["user_id"] != u["id"]:
                    return self.send_json(403, {"error": "Akses ditolak."})
                return self.send_json(200, {
                    "id": r["id"],
                    "status": r["status"],
                    "hasToken": bool(r["resume_token"]),
                    "resumeToken": r["resume_token"] if is_staff(u) else None,
                    "count": r["count"],
                    "reason": r["reason"],
                })

            # --- Monitoring & Security Events ---
            if path == "/api/monitor":
                u = self.require("staff")
                if not u:
                    return
                with connect() as c:
                    rows = c.execute(
                        """
                        SELECT a.id, a.user_id, a.mapel, a.kelas, a.started_at, a.updated_at, a.pelanggaran, a.submitted,
                               u.username, u.name
                        FROM attempts a
                        JOIN users u ON u.id=a.user_id
                        WHERE a.submitted=0 AND a.mapel!=''
                        ORDER BY a.updated_at DESC
                        """
                    ).fetchall()
                    active = []
                    for r in rows:
                        if not is_admin(u) and r["mapel"] not in (u.get("mapel") or []):
                            continue
                        active.append(dict(r))
                    summary = c.execute(
                        "SELECT COUNT(*) AS total, SUM(CASE WHEN submitted=1 THEN 1 ELSE 0 END) AS submitted FROM attempts"
                    ).fetchone()
                return self.send_json(200, {
                    "active": active,
                    "active_count": len(active),
                    "total_attempts": summary["total"] or 0,
                    "submitted_count": summary["submitted"] or 0,
                })

            if path == "/api/security-events":
                u = self.require("staff")
                if not u:
                    return
                with connect() as c:
                    rows = c.execute(
                        """
                        SELECT s.id, s.mapel, s.event_type, s.details, s.created_at,
                               u.username, u.name, u.class_name, u.kelas
                        FROM security_events s
                        JOIN users u ON u.id=s.user_id
                        ORDER BY s.id DESC LIMIT 1000
                        """
                    ).fetchall()
                out = []
                for r in rows:
                    if not is_admin(u) and r["mapel"] and r["mapel"] not in (u.get("mapel") or []):
                        continue
                    k_list = parse_json_safe(r["kelas"], [])
                    out.append({
                        "id": r["id"],
                        "mapel": r["mapel"],
                        "username": r["username"],
                        "name": r["name"],
                        "kelas": ", ".join(k_list) if k_list else r["class_name"],
                        "event_type": r["event_type"],
                        "details": r["details"],
                        "created_at": r["created_at"],
                    })
                return self.send_json(200, out)

            # --- Results ---
            if path == "/api/results":
                u = self.require("staff")
                if not u:
                    return
                with connect() as c:
                    rows = c.execute(
                        """
                        SELECT a.*, u.username, u.name AS user_name
                        FROM attempts a
                        JOIN users u ON u.id=a.user_id
                        WHERE a.submitted=1
                        ORDER BY a.submitted_at DESC, a.id DESC
                        """
                    ).fetchall()
                out = []
                for r in rows:
                    mapel = r["mapel"] or ""
                    if not self._can_manage_mapel(u, mapel):
                        continue
                    out.append({
                        "id": str(r["id"]),
                        "uid": str(r["user_id"]),
                        "nama": r["user_name"],
                        "username": r["username"],
                        "kelas": r["kelas"] or "Umum",
                        "mataPelajaran": mapel,
                        "skorPG": r["score"] if r["score"] is not None else 0,
                        "skor": r["score"] if r["score"] is not None else 0,
                        "pelanggaran": int(r["pelanggaran"] or 0),
                        "statusPelanggaran": r["status_pelanggaran"] or "NORMAL",
                        "waktuSubmit": r["submitted_at"] or r["started_at"],
                        "dikoreksiManual": bool(r["dikoreksi_manual"]),
                        "nilaiPerSoal": parse_json_safe(r["nilai_per_soal"], {}),
                    })
                return self.send_json(200, out)

            if path.startswith("/api/results/"):
                u = self.require("staff")
                if not u:
                    return
                aid = int(path.split("/")[3])
                with connect() as c:
                    r = c.execute(
                        "SELECT a.*, u.username, u.name AS user_name FROM attempts a JOIN users u ON u.id=a.user_id WHERE a.id=?",
                        (aid,),
                    ).fetchone()
                    if not r:
                        return self.send_json(404, {"error": "Hasil ujian tidak ditemukan."})
                    if not self._can_manage_mapel(u, r["mapel"]):
                        return self.send_json(403, {"error": "Akses ditolak."})
                    questions = fetch_questions_for_exam(c, r["mapel"], r["kelas"])
                answers = parse_json_safe(r["answers"], {})
                saved_scores = parse_json_safe(r["nilai_per_soal"], {})
                return self.send_json(200, {
                    "result": {
                        "id": str(r["id"]),
                        "uid": str(r["user_id"]),
                        "nama": r["user_name"],
                        "username": r["username"],
                        "kelas": r["kelas"] or "Umum",
                        "mataPelajaran": r["mapel"],
                        "skorPG": r["score"] if r["score"] is not None else 0,
                        "skor": r["score"] if r["score"] is not None else 0,
                        "pelanggaran": int(r["pelanggaran"] or 0),
                        "statusPelanggaran": r["status_pelanggaran"] or "NORMAL",
                        "waktuSubmit": r["submitted_at"] or r["started_at"],
                        "dikoreksiManual": bool(r["dikoreksi_manual"]),
                        "jawaban": answers,
                        "nilaiPerSoal": saved_scores,
                    },
                    "questions": questions,
                })

            if path == "/api/export/results":
                u = self.require("staff")
                if not u:
                    return
                mapel = (qs.get("mapel", [""])[0] or "").strip()
                kelas = (qs.get("kelas", [""])[0] or "").strip()
                if mapel and not self._can_manage_mapel(u, mapel):
                    return self.send_json(403, {"error": "Akses ditolak."})
                with connect() as c:
                    rows = c.execute(
                        "SELECT a.*, u.username, u.name AS user_name FROM attempts a JOIN users u ON u.id=a.user_id WHERE a.submitted=1 AND a.mapel=? AND a.kelas=? ORDER BY a.submitted_at DESC",
                        (mapel, kelas),
                    ).fetchall()
                    questions = fetch_questions_for_exam(c, mapel, kelas)
                headers = ["No", "Nama Siswa", "NIS / Username", "Mata Pelajaran", "Kelas", "Nilai Akhir", "Jumlah Pelanggaran", "Status Ujian", "Waktu Submit"]
                widths = [5, 25, 18, 22, 12, 12, 18, 16, 22]
                for idx, q in enumerate(questions, start=1):
                    short = re.sub(r"<[^>]*>", "", str(q.get("teks_soal") or "")).strip()
                    if len(short) > 40:
                        short = short[:40] + "..."
                    headers.append(f"Soal {idx} ({q['tipe']}): {short}")
                    widths.append(40)
                x_rows = [headers]
                for i, r in enumerate(rows, start=1):
                    ans_map = parse_json_safe(r["answers"], {})
                    row_vals = [
                        i, r["user_name"], r["username"], r["mapel"], r["kelas"],
                        r["score"] if r["score"] is not None else 0,
                        int(r["pelanggaran"] or 0),
                        r["status_pelanggaran"] or "NORMAL",
                        r["submitted_at"] or "",
                    ]
                    for q in questions:
                        qid = str(q["id"])
                        jwb = ans_map.get(qid, "-")
                        kunci = q.get("kunci_jawaban", "-")
                        tipe = q.get("tipe", "PG")
                        if tipe in ("PG", "PGK"):
                            ok = score_question(q, jwb) > 0
                            j_str = ",".join(jwb) if isinstance(jwb, list) else str(jwb)
                            k_str = ",".join(kunci) if isinstance(kunci, list) else str(kunci)
                            row_vals.append(f"{j_str} [Kunci: {k_str}] ({'BENAR' if ok else 'SALAH'})")
                        elif tipe == "Menjodohkan":
                            row_vals.append(json.dumps(jwb, ensure_ascii=False) if isinstance(jwb, dict) else str(jwb))
                        else:
                            row_vals.append(str(jwb))
                    x_rows.append(row_vals)
                xlsx = write_xlsx_bytes([{"name": "Analisis Hasil Ujian", "rows": x_rows, "widths": widths, "freeze_top": True}])
                safe_m = re.sub(r"[^a-zA-Z0-9\-_]+", "_", mapel or "Semua")
                safe_k = re.sub(r"[^a-zA-Z0-9\-_]+", "_", kelas or "Semua")
                return self.send_download(
                    xlsx,
                    f"Hasil_Lengkap_CBT_{safe_m}_{safe_k}.xlsx",
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                )

            # --- Clean HTML routes & static assets ---
            route_map = {
                "/": "index.html",
                "/login": "index.html",
                "/registrasi": "registrasi.html",
                "/registrasi/": "registrasi.html",
                "/dashboard": "dashboard.html",
                "/dashboard/": "dashboard.html",
                "/attempt": "attempt.html",
                "/attempt/": "attempt.html",
            }
            rel = route_map.get(path, path.lstrip("/"))
            file = (WEB / rel).resolve()
            if not file.is_relative_to(WEB.resolve()) or not file.is_file():
                self.send_error(404)
                return
            data = file.read_bytes()
            typ = mimetypes.guess_type(file.name)[0] or "application/octet-stream"
            if file.suffix in (".html", ".js", ".css", ".json"):
                typ += "; charset=utf-8"
            self.send_response(200)
            self.send_header("Content-Type", typ)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        except Exception as e:
            self.send_json(500, {"error": f"Kesalahan server: {e}"})

    # ------------------------------------------------------------------ POST
    def do_POST(self):
        path = urlparse(self.path).path
        try:
            # Binary media upload endpoint
            if path == "/api/upload":
                u = self.require("staff")
                if not u:
                    return
                orig_name = self.headers.get("X-Filename", "upload.bin")
                ext = Path(orig_name).suffix.lower()
                if ext not in ALLOWED_UPLOAD_EXTS:
                    return self.send_json(400, {"error": f"Format file '{ext}' tidak didukung. Gunakan gambar, audio, atau video."})
                raw = self.raw_body(25_000_000)
                if not raw:
                    return self.send_json(400, {"error": "File kosong."})
                safe_name = f"{int(time.time())}_{secrets.token_hex(6)}{ext}"
                (UPLOADS / safe_name).write_bytes(raw)
                mtype = "image"
                if ext in (".mp4", ".webm", ".mov"):
                    mtype = "video"
                elif ext in (".mp3", ".wav", ".ogg", ".m4a"):
                    mtype = "audio"
                return self.send_json(201, {"url": f"/uploads/{safe_name}", "type": mtype})

            # Multipart/binary file import for questions (.xlsx / .docx)
            if path == "/api/questions/import":
                u = self.require("staff")
                if not u:
                    return
                filename = self.headers.get("X-Filename", "")
                mapel = self.headers.get("X-Mapel", "").strip()
                kelas_hdr = self.headers.get("X-Kelas", "[]")
                kelas_list = parse_json_safe(kelas_hdr, normalize_list(kelas_hdr))
                if not mapel:
                    return self.send_json(400, {"error": "Mata pelajaran wajib dipilih."})
                if not self._can_manage_mapel(u, mapel):
                    return self.send_json(403, {"error": "Anda tidak memiliki akses untuk mapel ini."})
                if not kelas_list:
                    kelas_list = ["Umum"]
                raw = self.raw_body(20_000_000)
                if filename.lower().endswith(".docx"):
                    text = extract_docx_text(raw)
                    rows = parse_doc_text_to_rows(text)
                elif filename.lower().endswith(".xlsx"):
                    rows = read_xlsx_rows(raw)
                else:
                    return self.send_json(400, {"error": "Format file harus .xlsx atau .docx."})
                if not rows:
                    return self.send_json(400, {"error": "File kosong atau tidak sesuai format Template!"})
                k_key = kelas_key_of(kelas_list)
                count = self._insert_imported_questions(mapel, kelas_list, k_key, rows)
                return self.send_json(201, {"ok": True, "imported": count, "mapel": mapel, "kelasKey": k_key})

            # Mass user Excel import
            if path == "/api/register/massal":
                u_curr = self.current_user()
                admin_mode = bool(u_curr and is_admin(u_curr))
                role = self.headers.get("X-Role", "siswa").strip().lower()
                if role not in ("siswa", "guru"):
                    role = "siswa"
                with connect() as c:
                    reg_status = get_setting(c, "status_registrasi", {"siswa_aktif": True, "guru_aktif": True})
                if not admin_mode:
                    if role == "siswa" and not reg_status.get("siswa_aktif", True):
                        return self.send_json(403, {"error": "Pendaftaran massal Siswa sedang ditutup."})
                    if role == "guru" and not reg_status.get("guru_aktif", True):
                        return self.send_json(403, {"error": "Pendaftaran massal Guru sedang ditutup."})
                raw = self.raw_body(15_000_000)
                rows = read_xlsx_rows(raw)
                if not rows:
                    return self.send_json(400, {"error": "Data Excel kosong atau tidak sesuai template."})
                ok_cnt, err_cnt, errors = 0, 0, []
                with connect() as c:
                    new_mapel, new_kelas = [], []
                    for r in rows:
                        nama = str(r.get("Nama Lengkap") or r.get("Nama") or "").strip()
                        if role == "siswa":
                            uname = str(r.get("NIS") or r.get("Username") or "").replace(" ", "").strip().upper()
                        else:
                            uname = str(r.get("ID Guru") or r.get("Username") or "").replace(" ", "").strip().upper()
                        pw = str(r.get("Password") or "123456").strip()
                        if len(pw) < 6:
                            pw = pw.ljust(6, "0")
                        if not nama or not uname:
                            err_cnt += 1
                            continue
                        if role == "siswa":
                            k_val = str(r.get("Kelas") or "").strip()
                            k_list = [k_val] if k_val else []
                            m_list = []
                            if k_val:
                                new_kelas.append(k_val)
                        else:
                            m_list = normalize_list(r.get("Mata Pelajaran (Pisahkan koma)") or r.get("Mata Pelajaran") or "")
                            k_list = normalize_list(r.get("Kelas Ajar (Pisahkan koma)") or r.get("Kelas") or "")
                            new_mapel.extend(m_list)
                            new_kelas.extend(k_list)
                        try:
                            c.execute(
                                "INSERT INTO users(username,name,role,roles,class_name,kelas,mapel,password_hash) VALUES(?,?,?,?,?,?,?,?)",
                                (
                                    uname.lower(), nama, role, json.dumps([role]),
                                    k_list[0] if k_list else "", json.dumps(k_list, ensure_ascii=False),
                                    json.dumps(m_list, ensure_ascii=False), hash_pw(pw),
                                ),
                            )
                            ok_cnt += 1
                        except sqlite3.IntegrityError:
                            err_cnt += 1
                            errors.append(f"{uname} sudah terdaftar")
                    if new_mapel or new_kelas:
                        merge_academic_master(c, new_mapel, new_kelas)
                return self.send_json(200, {"ok": True, "successCount": ok_cnt, "errorCount": err_cnt, "errors": errors[:20]})

            data = self.json_body()

            # --- Login ---
            if path == "/api/login":
                username = str(data.get("username", "")).strip().lower()
                pw = str(data.get("password", ""))
                client_ip = self.client_address[0]
                if login_blocked("ip:" + client_ip, 300, 300) or login_blocked("user:" + username, 8, 300):
                    return self.send_json(429, {"error": "Terlalu banyak percobaan login. Coba lagi beberapa menit."})
                with connect() as c:
                    row = c.execute("SELECT * FROM users WHERE LOWER(username)=? AND active=1", (username,)).fetchone()
                    if not row or not verify_pw(pw, row["password_hash"]):
                        record_login_failure("ip:" + client_ip, 300, 300)
                        record_login_failure("user:" + username, 8, 300)
                        return self.send_json(401, {"error": "Username atau password tidak valid. Silakan coba lagi."})
                    with LOGIN_LOCK:
                        LOGIN_FAILURES.pop("user:" + username, None)
                    u = serialize_user(row)
                    sid = create_session(c, u)
                return self.send_json(
                    200,
                    {"user": u, "session_token": sid},
                    headers={"Set-Cookie": f"cbt_session={sid}; HttpOnly; SameSite=Lax; Path=/; Max-Age={SESSION_TTL}"},
                )

            if path == "/api/logout":
                destroy_session(self.session_id())
                return self.send_json(
                    200,
                    {"ok": True},
                    headers={"Set-Cookie": "cbt_session=; Max-Age=0; SameSite=Lax; Path=/; HttpOnly"},
                )

            # --- Registration (public or admin multi-role) ---
            if path == "/api/register":
                u_curr = self.current_user()
                admin_mode = bool(u_curr and is_admin(u_curr))
                with connect() as c:
                    reg_status = get_setting(c, "status_registrasi", {"siswa_aktif": True, "guru_aktif": True})
                roles = [str(r).strip().lower() for r in normalize_list(data.get("role", ["siswa"]))]
                if not roles:
                    return self.send_json(400, {"error": "Pilih minimal 1 role akun."})
                if not admin_mode:
                    # Non-admin can only register siswa or guru
                    if "admin" in roles or any(r not in ("siswa", "guru") for r in roles):
                        return self.send_json(403, {"error": "Role tersebut hanya dapat dibuat oleh Administrator."})
                    if "siswa" in roles and not reg_status.get("siswa_aktif", True):
                        return self.send_json(403, {"error": "Pendaftaran siswa sedang ditutup."})
                    if "guru" in roles and not reg_status.get("guru_aktif", True):
                        return self.send_json(403, {"error": "Pendaftaran guru sedang ditutup."})

                nama = str(data.get("nama") or data.get("name") or "").strip()
                username = re.sub(r"\s+", "", str(data.get("username", ""))).upper()
                pw = str(data.get("password", ""))
                if not nama or not username or len(pw) < 6:
                    return self.send_json(400, {"error": "Nama, username, dan password minimal 6 karakter wajib diisi."})
                kelas = normalize_list(data.get("kelas", []))
                mapel = normalize_list(data.get("mapel", []))
                has_student = "siswa" in roles
                has_teacher = "guru" in roles
                if not admin_mode:
                    if has_student and not has_teacher and not re.fullmatch(r"\d{10}", username):
                        return self.send_json(400, {"error": "NIS siswa harus berupa 10 digit angka."})
                    if has_teacher and not has_student and not re.fullmatch(r"[A-Z]\d{2}[A-Z]\d-\d{3}", username):
                        return self.send_json(400, {"error": "Format ID Guru tidak sesuai. Contoh: E24H6-223."})
                try:
                    with connect() as c:
                        c.execute(
                            "INSERT INTO users(username,name,role,roles,class_name,kelas,mapel,password_hash) VALUES(?,?,?,?,?,?,?,?)",
                            (
                                username.lower(), nama, roles[0], json.dumps(roles, ensure_ascii=False),
                                kelas[0] if kelas else "", json.dumps(kelas, ensure_ascii=False),
                                json.dumps(mapel, ensure_ascii=False), hash_pw(pw),
                            ),
                        )
                        merge_academic_master(c, mapel, kelas)
                except sqlite3.IntegrityError:
                    return self.send_json(409, {"error": "ID/Username sudah terdaftar!"})
                return self.send_json(201, {"ok": True, "admin_mode": admin_mode})

            # --- Authenticated endpoints below ---
            u = self.require()
            if not u:
                return

            if path == "/api/master":
                if not is_admin(u):
                    return self.send_json(403, {"error": "Khusus Administrator."})
                if "status_registrasi" in data:
                    aktif = bool(data["status_registrasi"])
                    with connect() as c:
                        set_setting(c, "status_registrasi", {"siswa_aktif": aktif, "guru_aktif": aktif})
                    return self.send_json(200, {"ok": True})
                mtype = str(data.get("type", "")).lower()
                val = str(data.get("value", "")).strip()
                if mtype not in ("mapel", "kelas") or not val:
                    return self.send_json(400, {"error": "Tipe dan nama data wajib diisi."})
                with connect() as c:
                    merge_academic_master(c, [val] if mtype == "mapel" else [], [val] if mtype == "kelas" else [])
                return self.send_json(201, {"ok": True})

            if path == "/api/users":
                if not is_admin(u):
                    return self.send_json(403, {"error": "Khusus Administrator."})
                username = str(data.get("username", "")).strip().lower()
                name = str(data.get("name") or data.get("nama") or "").strip()
                pw = str(data.get("password", ""))
                roles = [r.lower() for r in normalize_list(data.get("role", ["siswa"]))] or ["siswa"]
                kelas = normalize_list(data.get("kelas") or data.get("class_name") or [])
                mapel = normalize_list(data.get("mapel") or [])
                if not username or not name or len(pw) < 6:
                    return self.send_json(400, {"error": "Username, nama, dan password minimal 6 karakter wajib diisi."})
                try:
                    with connect() as c:
                        c.execute(
                            "INSERT INTO users(username,name,role,roles,class_name,kelas,mapel,password_hash) VALUES(?,?,?,?,?,?,?,?)",
                            (username, name, roles[0], json.dumps(roles), kelas[0] if kelas else "", json.dumps(kelas), json.dumps(mapel), hash_pw(pw)),
                        )
                        merge_academic_master(c, mapel, kelas)
                except sqlite3.IntegrityError:
                    return self.send_json(409, {"error": "Username sudah digunakan."})
                return self.send_json(201, {"ok": True})

            if path == "/api/questions":
                if not is_staff(u):
                    return self.send_json(403, {"error": "Khusus Guru / Administrator."})
                mapel = str(data.get("mataPelajaran") or data.get("subject") or "").strip()
                if not mapel or not self._can_manage_mapel(u, mapel):
                    return self.send_json(403, {"error": "Anda tidak memiliki akses untuk mata pelajaran ini."})
                kelas = normalize_list(data.get("kelas", [])) or ["Umum"]
                tipe = str(data.get("tipe", "PG")).strip()
                teks = str(data.get("teks_soal", "")).strip()
                nomor = int(data.get("nomor_soal") or 1)
                bobot = float(data.get("bobot") or 1)
                media_soal = data.get("media_soal")
                opsi = data.get("opsi") or {}
                opsi_media = data.get("opsi_media") or {}
                pasangan = data.get("pasangan") or []
                kunci = data.get("kunci_jawaban", "")
                if not teks:
                    return self.send_json(400, {"error": "Pertanyaan wajib diisi."})
                with connect() as c:
                    c.execute(
                        """
                        INSERT INTO questions(subject,grade,kelas,nomor_soal,type,prompt,media_soal,options,opsi_media,pasangan,answer,points,created_at,updated_at)
                        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                        """,
                        (
                            mapel, ",".join(kelas), json.dumps(kelas, ensure_ascii=False), nomor, tipe, teks,
                            json.dumps(media_soal, ensure_ascii=False) if media_soal else None,
                            json.dumps(opsi, ensure_ascii=False),
                            json.dumps(opsi_media, ensure_ascii=False),
                            json.dumps(pasangan, ensure_ascii=False),
                            json.dumps(kunci, ensure_ascii=False),
                            bobot, now_iso(), now_iso(),
                        ),
                    )
                    merge_academic_master(c, [mapel], [k for k in kelas if k != "Umum"])
                    normalize_question_order(c, mapel, kelas_key_of(kelas))
                return self.send_json(201, {"ok": True})

            if path == "/api/questions/reorder":
                if not is_staff(u):
                    return self.send_json(403, {"error": "Khusus Guru / Administrator."})
                id_a = int(data.get("id_a"))
                id_b = int(data.get("id_b"))
                with connect() as c:
                    a = c.execute("SELECT id, subject, nomor_soal FROM questions WHERE id=?", (id_a,)).fetchone()
                    b = c.execute("SELECT id, subject, nomor_soal FROM questions WHERE id=?", (id_b,)).fetchone()
                    if not a or not b:
                        return self.send_json(404, {"error": "Soal tidak ditemukan."})
                    if not self._can_manage_mapel(u, a["subject"]):
                        return self.send_json(403, {"error": "Akses ditolak."})
                    na, nb = int(a["nomor_soal"] or 1), int(b["nomor_soal"] or 1)
                    if na == nb:
                        nb = na + 1
                    c.execute("UPDATE questions SET nomor_soal=?, updated_at=? WHERE id=?", (nb, now_iso(), id_a))
                    c.execute("UPDATE questions SET nomor_soal=?, updated_at=? WHERE id=?", (na, now_iso(), id_b))
                return self.send_json(200, {"ok": True})

            if path == "/api/questions/bulk-weight":
                if not is_staff(u):
                    return self.send_json(403, {"error": "Khusus Guru / Administrator."})
                mapel = str(data.get("mapel", "")).strip()
                k_key = str(data.get("kelasKey", "")).strip()
                if not self._can_manage_mapel(u, mapel):
                    return self.send_json(403, {"error": "Akses ditolak."})
                weights = {
                    "PG": max(0.1, float(data.get("PG") or 1)),
                    "PGK": max(0.1, float(data.get("PGK") or 1)),
                    "MENJODOHKAN": max(0.1, float(data.get("Menjodohkan") or 1)),
                    "ESSAY": max(0.1, float(data.get("Essay") or 1)),
                }
                updated = 0
                with connect() as c:
                    rows = c.execute("SELECT id, kelas, type, points FROM questions WHERE subject=?", (mapel,)).fetchall()
                    for r in rows:
                        if k_key and kelas_key_of(parse_json_safe(r["kelas"], ["Umum"])) != k_key:
                            continue
                        t = str(r["type"] or "PG").upper()
                        key = "ESSAY" if ("ESSAY" in t or "ESAI" in t) else ("MENJODOHKAN" if "JODOH" in t else ("PGK" if "PGK" in t else "PG"))
                        target_b = weights[key]
                        if float(r["points"] or 0) != target_b:
                            c.execute("UPDATE questions SET points=?, updated_at=? WHERE id=?", (target_b, now_iso(), r["id"]))
                            updated += 1
                return self.send_json(200, {"ok": True, "updated": updated})

            if path == "/api/questions/bulk-classes":
                if not is_staff(u):
                    return self.send_json(403, {"error": "Khusus Guru / Administrator."})
                mapel = str(data.get("mapel", "")).strip()
                old_key = str(data.get("oldKelasKey", "")).strip()
                new_kelas = normalize_list(data.get("newKelas", [])) or ["Umum"]
                if not self._can_manage_mapel(u, mapel):
                    return self.send_json(403, {"error": "Akses ditolak."})
                updated = 0
                with connect() as c:
                    rows = c.execute("SELECT id, kelas FROM questions WHERE subject=?", (mapel,)).fetchall()
                    for r in rows:
                        if old_key and kelas_key_of(parse_json_safe(r["kelas"], ["Umum"])) != old_key:
                            continue
                        c.execute(
                            "UPDATE questions SET kelas=?, grade=?, updated_at=? WHERE id=?",
                            (json.dumps(new_kelas, ensure_ascii=False), ",".join(new_kelas), now_iso(), r["id"]),
                        )
                        updated += 1
                    merge_academic_master(c, [mapel], [k for k in new_kelas if k != "Umum"])
                return self.send_json(200, {"ok": True, "updated": updated})

            if path == "/api/questions/package/delete":
                if not is_staff(u):
                    return self.send_json(403, {"error": "Khusus Guru / Administrator."})
                mapel = str(data.get("mapel", "")).strip()
                k_key = str(data.get("kelasKey", "")).strip()
                if not self._can_manage_mapel(u, mapel):
                    return self.send_json(403, {"error": "Akses ditolak."})
                with connect() as c:
                    rows = c.execute("SELECT id, kelas FROM questions WHERE subject=?", (mapel,)).fetchall()
                    del_ids = [r["id"] for r in rows if kelas_key_of(parse_json_safe(r["kelas"], ["Umum"])) == k_key]
                    for qid in del_ids:
                        c.execute("DELETE FROM questions WHERE id=?", (qid,))
                    classes = normalize_list(k_key)
                    for skey, prefix in (("waktu_ujian", ""), ("jadwal_ujian", ""), ("token_ujian", "token_"), ("acak_soal", "")):
                        cur = get_setting(c, skey, {}) or {}
                        changed = False
                        for cls in classes:
                            fk = f"{prefix}{mapel}_{cls}"
                            if fk in cur:
                                cur.pop(fk, None)
                                changed = True
                        if changed:
                            set_setting(c, skey, cur)
                return self.send_json(200, {"ok": True, "deleted": len(del_ids)})

            if path == "/api/attempt/start":
                mapel = str(data.get("mapel", "")).strip()
                kelas = str(data.get("kelas", "")).strip()
                token_input = str(data.get("token", "")).strip().upper()
                link_mode = bool(data.get("link_mode", False))
                preview = bool(data.get("preview", False)) and is_staff(u)
                if not mapel or not kelas:
                    return self.send_json(400, {"error": "Pilih Mapel dan Kelas Anda terlebih dahulu!"})

                with connect() as c:
                    jadwal_data = get_setting(c, "jadwal_ujian", {}) or {}
                    waktu_data = get_setting(c, "waktu_ujian", {}) or {}
                    token_data = get_setting(c, "token_ujian", {}) or {}
                    acak_data = get_setting(c, "acak_soal", {}) or {}
                    jkey = f"{mapel}_{kelas}"
                    durasi_menit = int(waktu_data.get(jkey) or 90)
                    jadwal_str = jadwal_data.get(jkey, "")

                    if not preview and jadwal_str:
                        try:
                            start_dt = datetime.datetime.fromisoformat(jadwal_str)
                            start_ts = start_dt.timestamp()
                            end_ts = start_ts + durasi_menit * 60
                            now_ts = time.time()
                            if now_ts < start_ts:
                                fmt = start_dt.strftime("%d/%m/%Y %H:%M")
                                return self.send_json(403, {"error": f"Akses Ditolak: Ujian belum dimulai! Dijadwalkan terbuka pada: {fmt} WIB."})
                            if now_ts > end_ts:
                                return self.send_json(403, {"error": "Akses Ditolak: Waktu pelaksanaan ujian ini sudah berakhir."})
                        except ValueError:
                            pass

                    if not preview and not link_mode:
                        t_raw = token_data.get(f"token_{jkey}")
                        t_code = (t_raw.get("code", "") if isinstance(t_raw, dict) else str(t_raw or "")).strip().upper() if t_raw else ""
                        if t_code and token_input != t_code:
                            return self.send_json(403, {"error": "Token yang Anda masukkan SALAH!"})

                    q_rows = c.execute("SELECT * FROM questions WHERE subject=?", (mapel,)).fetchall()
                    matched_rows = []
                    for r in q_rows:
                        k_list = parse_json_safe(r["kelas"], ["Umum"])
                        if not k_list or "Umum" in k_list or kelas in k_list:
                            matched_rows.append(r)
                    if not matched_rows:
                        return self.send_json(404, {"error": "Soal belum tersedia untuk kelas & mapel ini."})

                    is_acak = bool(acak_data.get(jkey, False))
                    if preview:
                        qs = [serialize_question(r, include_answer=False) for r in matched_rows]
                        if is_acak:
                            random.shuffle(qs)
                        else:
                            qs.sort(key=lambda x: (int(x["nomor_soal"] or 0), x["id"]))
                        return self.send_json(200, {
                            "preview": True,
                            "attempt_id": None,
                            "durasi_detik": durasi_menit * 60,
                            "remaining_detik": durasi_menit * 60,
                            "questions": qs,
                            "answers": {},
                            "ragu": {},
                            "pelanggaran": 0,
                        })

                    # Check existing attempt for student
                    existing = c.execute(
                        "SELECT * FROM attempts WHERE user_id=? AND mapel=? AND kelas=? ORDER BY id DESC LIMIT 1",
                        (u["id"], mapel, kelas),
                    ).fetchone()
                    if existing and existing["submitted"]:
                        return self.send_json(409, {"error": "Anda sudah mengumpulkan ujian ini. Hubungi pengawas jika perlu mengulang."})

                    row_map = {str(r["id"]): r for r in matched_rows}
                    if existing:
                        attempt_id = existing["id"]
                        order = parse_json_safe(existing["question_order"], [])
                        ordered_ids = [str(qid) for qid in order if str(qid) in row_map]
                        if len(ordered_ids) < len(row_map):
                            extra = [str(r["id"]) for r in matched_rows if str(r["id"]) not in ordered_ids]
                            ordered_ids.extend(extra)
                        answers = parse_json_safe(existing["answers"], {})
                        ragu = parse_json_safe(existing["ragu"], {})
                        pelanggaran = int(existing["pelanggaran"] or 0)
                        try:
                            started_dt = datetime.datetime.fromisoformat(existing["started_at"])
                            if started_dt.tzinfo is None:
                                started_dt = started_dt.replace(tzinfo=datetime.timezone.utc)
                            elapsed = int(time.time() - started_dt.timestamp())
                        except Exception:
                            elapsed = 0
                        remaining = max(0, durasi_menit * 60 - elapsed)
                    else:
                        qs_tmp = [serialize_question(r, include_answer=False) for r in matched_rows]
                        if is_acak:
                            random.shuffle(qs_tmp)
                        else:
                            qs_tmp.sort(key=lambda x: (int(x["nomor_soal"] or 0), x["id"]))
                        ordered_ids = [str(q["id"]) for q in qs_tmp]
                        cur = c.execute(
                            """
                            INSERT INTO attempts(user_id,mapel,kelas,answers,ragu,question_order,duration_minutes,submitted,pelanggaran,status_pelanggaran,started_at,updated_at)
                            VALUES(?,?,?,'{}','{}',?,?,0,0,'NORMAL',?,?)
                            """,
                            (u["id"], mapel, kelas, json.dumps(ordered_ids), durasi_menit, now_iso(), now_iso()),
                        )
                        attempt_id = cur.lastrowid
                        answers = {}
                        ragu = {}
                        pelanggaran = 0
                        remaining = durasi_menit * 60

                    questions = [serialize_question(row_map[qid], include_answer=False) for qid in ordered_ids]
                    return self.send_json(200, {
                        "preview": False,
                        "attempt_id": attempt_id,
                        "durasi_detik": durasi_menit * 60,
                        "remaining_detik": remaining,
                        "questions": questions,
                        "answers": answers,
                        "ragu": ragu,
                        "pelanggaran": pelanggaran,
                    })

            if path == "/api/attempt/save":
                aid = int(data.get("attempt_id") or 0)
                if not aid:
                    return self.send_json(400, {"error": "ID sesi ujian tidak valid."})
                with connect() as c:
                    att = c.execute("SELECT user_id, submitted FROM attempts WHERE id=?", (aid,)).fetchone()
                    if not att or att["user_id"] != u["id"]:
                        return self.send_json(403, {"error": "Sesi tidak ditemukan."})
                    if att["submitted"]:
                        return self.send_json(409, {"error": "Ujian sudah dikumpulkan."})
                    c.execute(
                        "UPDATE attempts SET answers=?, ragu=?, updated_at=? WHERE id=?",
                        (
                            json.dumps(data.get("answers", {}), ensure_ascii=False),
                            json.dumps(data.get("ragu", {}), ensure_ascii=False),
                            now_iso(), aid,
                        ),
                    )
                return self.send_json(200, {"ok": True})

            if path == "/api/attempt/submit":
                aid = int(data.get("attempt_id") or 0)
                status_akhir = str(data.get("status", "NORMAL")).upper().strip()[:40]
                if status_akhir not in ("NORMAL", "WAKTU HABIS", "DISKUALIFIKASI", "DIHENTIKAN PAKSA"):
                    status_akhir = "NORMAL"
                with connect() as c:
                    att = c.execute("SELECT * FROM attempts WHERE id=?", (aid,)).fetchone()
                    if not att or att["user_id"] != u["id"]:
                        return self.send_json(403, {"error": "Sesi ujian tidak ditemukan."})
                    if att["submitted"]:
                        return self.send_json(200, {"ok": True, "score": att["score"], "already_submitted": True})
                    answers = data.get("answers")
                    if not isinstance(answers, dict):
                        answers = parse_json_safe(att["answers"], {})
                    ragu = data.get("ragu")
                    if not isinstance(ragu, dict):
                        ragu = parse_json_safe(att["ragu"], {})
                    pelanggaran = max(int(att["pelanggaran"] or 0), int(data.get("pelanggaran") or 0))
                    questions = fetch_questions_for_exam(c, att["mapel"], att["kelas"])
                    final_score, per_soal = compute_attempt_scores(questions, answers)
                    c.execute(
                        """
                        UPDATE attempts SET answers=?, ragu=?, nilai_per_soal=?, score=?, submitted=1,
                        pelanggaran=?, status_pelanggaran=?, submitted_at=?, updated_at=?
                        WHERE id=?
                        """,
                        (
                            json.dumps(answers, ensure_ascii=False),
                            json.dumps(ragu, ensure_ascii=False),
                            json.dumps(per_soal, ensure_ascii=False),
                            final_score, pelanggaran, status_akhir, now_iso(), now_iso(), aid,
                        ),
                    )
                return self.send_json(200, {"ok": True, "score": final_score})

            if path == "/api/security/violations":
                aid = int(data.get("attempt_id") or 0) or None
                mapel = str(data.get("mataPelajaran", "")).strip()
                kelas = str(data.get("kelas", "")).strip()
                reason = str(data.get("reason", "Pelanggaran terdeteksi")).strip()[:250]
                event_type = str(data.get("event_type", "tab_hidden")).strip()[:40]
                with connect() as c:
                    count = 1
                    if aid:
                        att = c.execute("SELECT user_id, pelanggaran, submitted FROM attempts WHERE id=?", (aid,)).fetchone()
                        if att and att["user_id"] == u["id"] and not att["submitted"]:
                            count = int(att["pelanggaran"] or 0) + 1
                            c.execute("UPDATE attempts SET pelanggaran=?, updated_at=? WHERE id=?", (count, now_iso(), aid))
                    c.execute(
                        "INSERT INTO security_events(attempt_id,user_id,mapel,event_type,details,created_at) VALUES(?,?,?,?,?,?)",
                        (aid, u["id"], mapel, event_type, reason, now_iso()),
                    )
                    # Auto-issue token immediately so even if proctor dashboard opens a second later it's ready,
                    # OR leave pending until proctor dashboard fetches it (like online!). Leaving pending ensures
                    # the proctor sees it first on dashboard.
                    cur = c.execute(
                        """
                        INSERT INTO security_violations(attempt_id,user_id,nama,username,kelas,mata_pelajaran,reason,count,status,created_at)
                        VALUES(?,?,?,?,?,?,?,?,'pending',?)
                        """,
                        (aid, u["id"], u["nama"], u["username"], kelas, mapel, reason, count, now_iso()),
                    )
                    vid = cur.lastrowid
                return self.send_json(201, {"ok": True, "id": vid, "count": count})

            if path.startswith("/api/security/violations/") and path.endswith("/resume"):
                vid = int(path.split("/")[4])
                supplied = str(data.get("token", "")).strip().upper()
                with connect() as c:
                    v = c.execute("SELECT * FROM security_violations WHERE id=?", (vid,)).fetchone()
                    if not v or v["user_id"] != u["id"]:
                        return self.send_json(404, {"error": "Data pelanggaran tidak ditemukan."})
                    if v["status"] == "disqualified":
                        return self.send_json(403, {"error": "Ujian telah dihentikan oleh pengawas."})
                    expected = str(v["resume_token"] or "").strip().upper()
                    if not expected or supplied != expected:
                        return self.send_json(400, {"error": "Token salah. Gunakan token yang tampil pada dashboard pengawas."})
                    c.execute("UPDATE security_violations SET status='resumed', resumed_at=? WHERE id=?", (now_iso(), vid))
                return self.send_json(200, {"ok": True})

            if path.startswith("/api/security/violations/") and path.endswith("/action"):
                if not is_staff(u):
                    return self.send_json(403, {"error": "Khusus Guru / Administrator."})
                vid = int(path.split("/")[4])
                action = str(data.get("action", "dismiss")).lower()
                with connect() as c:
                    v = c.execute("SELECT * FROM security_violations WHERE id=?", (vid,)).fetchone()
                    if not v:
                        return self.send_json(404, {"error": "Notifikasi tidak ditemukan."})
                    if action == "disqualify":
                        c.execute("UPDATE security_violations SET status='disqualified', dismissed_at=?, dismissed_by=? WHERE id=?", (now_iso(), u["id"], vid))
                        if v["attempt_id"]:
                            att = c.execute("SELECT * FROM attempts WHERE id=?", (v["attempt_id"],)).fetchone()
                            if att and not att["submitted"]:
                                qs = fetch_questions_for_exam(c, att["mapel"], att["kelas"])
                                ans = parse_json_safe(att["answers"], {})
                                final_score, per_soal = compute_attempt_scores(qs, ans)
                                c.execute(
                                    "UPDATE attempts SET submitted=1, score=?, nilai_per_soal=?, status_pelanggaran='DIHENTIKAN PAKSA', submitted_at=? WHERE id=?",
                                    (final_score, json.dumps(per_soal), now_iso(), att["id"]),
                                )
                    else:
                        c.execute("UPDATE security_violations SET status='dismissed', dismissed_at=?, dismissed_by=? WHERE id=?", (now_iso(), u["id"], vid))
                return self.send_json(200, {"ok": True})

            if path == "/api/results/clear":
                if not is_staff(u):
                    return self.send_json(403, {"error": "Khusus Guru / Administrator."})
                mapel = str(data.get("mapel", "")).strip()
                kelas = str(data.get("kelas", "")).strip()
                if not self._can_manage_mapel(u, mapel):
                    return self.send_json(403, {"error": "Akses ditolak."})
                with connect() as c:
                    cur = c.execute("DELETE FROM attempts WHERE submitted=1 AND mapel=? AND kelas=?", (mapel, kelas))
                    deleted = cur.rowcount
                return self.send_json(200, {"ok": True, "deleted": deleted})

            return self.send_json(404, {"error": "Endpoint tidak ditemukan."})
        except Exception as e:
            return self.send_json(400, {"error": str(e)})

    # ------------------------------------------------------------------ PUT
    def do_PUT(self):
        path = urlparse(self.path).path
        try:
            u = self.require()
            if not u:
                return
            data = self.json_body()

            # Akun Saya (self profile update with password verification)
            if path == "/api/me":
                nama = str(data.get("nama") or data.get("name") or "").strip()
                new_username = re.sub(r"\s+", "", str(data.get("username", u["username"]))).lower()
                old_pw = str(data.get("current_password", ""))
                new_pw = str(data.get("new_password", ""))
                if not nama or not new_username:
                    return self.send_json(400, {"error": "Nama lengkap dan username wajib diisi."})
                uname_changed = new_username != u["username"].lower()
                pw_changed = bool(new_pw)
                if pw_changed and len(new_pw) < 6:
                    return self.send_json(400, {"error": "Password baru minimal 6 karakter."})
                with connect() as c:
                    row = c.execute("SELECT * FROM users WHERE id=?", (u["id"],)).fetchone()
                    if (uname_changed or pw_changed) and (not old_pw or not verify_pw(old_pw, row["password_hash"])):
                        return self.send_json(400, {"error": "Password lama salah atau belum diisi."})
                    if uname_changed and c.execute("SELECT 1 FROM users WHERE LOWER(username)=? AND id!=?", (new_username, u["id"])).fetchone():
                        return self.send_json(409, {"error": "Username tersebut sudah digunakan akun lain."})
                    c.execute("UPDATE users SET name=?, username=? WHERE id=?", (nama, new_username, u["id"]))
                    if pw_changed:
                        c.execute("UPDATE users SET password_hash=? WHERE id=?", (hash_pw(new_pw), u["id"]))
                    updated_u = serialize_user(c.execute("SELECT * FROM users WHERE id=?", (u["id"],)).fetchone())
                invalidate_user_cache(u["id"])
                return self.send_json(200, {"ok": True, "user": updated_u})

            # Admin update any user
            if path.startswith("/api/users/"):
                if not is_admin(u):
                    return self.send_json(403, {"error": "Khusus Administrator."})
                uid = int(path.rsplit("/", 1)[1])
                with connect() as c:
                    row = c.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
                    if not row:
                        return self.send_json(404, {"error": "Pengguna tidak ditemukan."})
                    username = str(data.get("username", row["username"])).strip().lower()
                    if username != row["username"].lower() and c.execute("SELECT 1 FROM users WHERE LOWER(username)=? AND id!=?", (username, uid)).fetchone():
                        return self.send_json(409, {"error": "Username sudah dipakai."})
                    nama = str(data.get("nama") or data.get("name") or row["name"]).strip()
                    roles = [r.lower() for r in normalize_list(data.get("role"))] if "role" in data else parse_json_safe(row["roles"], [row["role"]])
                    if not roles:
                        roles = ["siswa"]
                    kelas = normalize_list(data.get("kelas")) if "kelas" in data else parse_json_safe(row["kelas"], [])
                    mapel = normalize_list(data.get("mapel")) if "mapel" in data else parse_json_safe(row["mapel"], [])
                    active = int(bool(data.get("active", row["active"])))
                    c.execute(
                        "UPDATE users SET username=?, name=?, role=?, roles=?, class_name=?, kelas=?, mapel=?, active=? WHERE id=?",
                        (username, nama, roles[0], json.dumps(roles), kelas[0] if kelas else "", json.dumps(kelas), json.dumps(mapel), active, uid),
                    )
                    new_pw = str(data.get("password", ""))
                    if new_pw:
                        if len(new_pw) < 6:
                            return self.send_json(400, {"error": "Password baru minimal 6 karakter."})
                        c.execute("UPDATE users SET password_hash=? WHERE id=?", (hash_pw(new_pw), uid))
                    merge_academic_master(c, mapel, kelas)
                invalidate_user_cache(uid)
                return self.send_json(200, {"ok": True, "passwordChanged": bool(data.get("password"))})

            # Package settings (jadwal, durasi, token, acak)
            if path == "/api/packages/settings":
                if not is_staff(u):
                    return self.send_json(403, {"error": "Khusus Guru / Administrator."})
                mapel = str(data.get("mapel", "")).strip()
                if not self._can_manage_mapel(u, mapel):
                    return self.send_json(403, {"error": "Akses ditolak."})
                classes = normalize_list(data.get("classes") or data.get("kelasKey") or [])
                jadwal = str(data.get("jadwal", "") or "").strip()
                durasi = str(data.get("durasi", "") or "").strip()
                token = str(data.get("token", "") or "").strip().upper()
                acak = bool(data.get("acak", False))
                with connect() as c:
                    j_all = get_setting(c, "jadwal_ujian", {}) or {}
                    w_all = get_setting(c, "waktu_ujian", {}) or {}
                    t_all = get_setting(c, "token_ujian", {}) or {}
                    a_all = get_setting(c, "acak_soal", {}) or {}
                    for cls in classes:
                        db_key = f"{mapel}_{cls}"
                        if durasi:
                            w_all[db_key] = durasi
                        else:
                            w_all.pop(db_key, None)
                        if jadwal:
                            j_all[db_key] = jadwal
                        else:
                            j_all.pop(db_key, None)
                        if token:
                            t_all[f"token_{db_key}"] = {"code": token, "active": True}
                        else:
                            t_all.pop(f"token_{db_key}", None)
                        a_all[db_key] = acak
                    set_setting(c, "jadwal_ujian", j_all)
                    set_setting(c, "waktu_ujian", w_all)
                    set_setting(c, "token_ujian", t_all)
                    set_setting(c, "acak_soal", a_all)
                return self.send_json(200, {"ok": True})

            # Update question
            if path.startswith("/api/questions/"):
                if not is_staff(u):
                    return self.send_json(403, {"error": "Khusus Guru / Administrator."})
                qid = int(path.rsplit("/", 1)[1])
                with connect() as c:
                    row = c.execute("SELECT * FROM questions WHERE id=?", (qid,)).fetchone()
                    if not row:
                        return self.send_json(404, {"error": "Soal tidak ditemukan."})
                    if not self._can_manage_mapel(u, row["subject"]):
                        return self.send_json(403, {"error": "Akses ditolak."})
                    media_val = row["media_soal"]
                    if "media_soal" in data and data["media_soal"] is not None:
                        media_val = json.dumps(data["media_soal"], ensure_ascii=False)
                    elif data.get("clear_media"):
                        media_val = None
                    opsi_media_val = row["opsi_media"]
                    if "opsi_media" in data and isinstance(data["opsi_media"], dict):
                        cur_om = parse_json_safe(row["opsi_media"], {}) or {}
                        cur_om.update(data["opsi_media"])
                        opsi_media_val = json.dumps(cur_om, ensure_ascii=False)
                    c.execute(
                        """
                        UPDATE questions SET nomor_soal=?, points=?, type=?, prompt=?, media_soal=?, options=?, opsi_media=?, pasangan=?, answer=?, updated_at=?
                        WHERE id=?
                        """,
                        (
                            int(data.get("nomor_soal", row["nomor_soal"] or 1)),
                            float(data.get("bobot", row["points"] or 1)),
                            str(data.get("tipe", row["type"])),
                            str(data.get("teks_soal", row["prompt"])),
                            media_val,
                            json.dumps(data.get("opsi", parse_json_safe(row["options"], {})), ensure_ascii=False),
                            opsi_media_val,
                            json.dumps(data.get("pasangan", parse_json_safe(row["pasangan"], [])), ensure_ascii=False),
                            json.dumps(data.get("kunci_jawaban", parse_json_safe(row["answer"], "")), ensure_ascii=False),
                            now_iso(), qid,
                        ),
                    )
                    k_list = parse_json_safe(row["kelas"], ["Umum"])
                    normalize_question_order(c, row["subject"], kelas_key_of(k_list))
                return self.send_json(200, {"ok": True})

            # Update result manual score / per-question scores
            if path.startswith("/api/results/") and path.endswith("/score"):
                if not is_staff(u):
                    return self.send_json(403, {"error": "Khusus Guru / Administrator."})
                aid = int(path.split("/")[3])
                with connect() as c:
                    att = c.execute("SELECT * FROM attempts WHERE id=?", (aid,)).fetchone()
                    if not att:
                        return self.send_json(404, {"error": "Hasil ujian tidak ditemukan."})
                    if not self._can_manage_mapel(u, att["mapel"]):
                        return self.send_json(403, {"error": "Akses ditolak."})
                    if isinstance(data.get("nilaiPerSoal"), dict):
                        qs = fetch_questions_for_exam(c, att["mapel"], att["kelas"])
                        ans = parse_json_safe(att["answers"], {})
                        final_score, per_soal = compute_attempt_scores(qs, ans, data["nilaiPerSoal"])
                        c.execute(
                            "UPDATE attempts SET nilai_per_soal=?, score=?, dikoreksi_manual=1, updated_at=? WHERE id=?",
                            (json.dumps(per_soal, ensure_ascii=False), final_score, now_iso(), aid),
                        )
                    else:
                        final_score = round(float(data.get("skor") or 0), 2)
                        c.execute(
                            "UPDATE attempts SET score=?, dikoreksi_manual=1, updated_at=? WHERE id=?",
                            (final_score, now_iso(), aid),
                        )
                return self.send_json(200, {"ok": True, "score": final_score})

            return self.send_json(404, {"error": "Endpoint tidak ditemukan."})
        except Exception as e:
            return self.send_json(400, {"error": str(e)})

    # ------------------------------------------------------------------ DELETE
    def do_DELETE(self):
        path = urlparse(self.path).path
        qs = parse_qs(urlparse(self.path).query)
        try:
            u = self.require()
            if not u:
                return
            if path == "/api/master":
                if not is_admin(u):
                    return self.send_json(403, {"error": "Khusus Administrator."})
                mtype = (qs.get("type", [""])[0] or "").lower()
                val = (qs.get("value", [""])[0] or "").strip()
                with connect() as c:
                    cur = get_setting(c, "data_akademik", {"list_mapel": [], "list_kelas": []}) or {}
                    if mtype == "mapel":
                        cur["list_mapel"] = [x for x in cur.get("list_mapel", []) if x != val]
                    elif mtype == "kelas":
                        cur["list_kelas"] = [x for x in cur.get("list_kelas", []) if x != val]
                    set_setting(c, "data_akademik", cur)
                return self.send_json(200, {"ok": True})

            if path.startswith("/api/users/"):
                if not is_admin(u):
                    return self.send_json(403, {"error": "Khusus Administrator."})
                uid = int(path.rsplit("/", 1)[1])
                if uid == u["id"]:
                    return self.send_json(400, {"error": "Tidak dapat menghapus akun yang sedang login."})
                with connect() as c:
                    c.execute("DELETE FROM users WHERE id=?", (uid,))
                invalidate_user_cache(uid)
                return self.send_json(200, {"ok": True})

            if path.startswith("/api/questions/"):
                if not is_staff(u):
                    return self.send_json(403, {"error": "Khusus Guru / Administrator."})
                qid = int(path.rsplit("/", 1)[1])
                with connect() as c:
                    row = c.execute("SELECT subject, kelas FROM questions WHERE id=?", (qid,)).fetchone()
                    if row and not self._can_manage_mapel(u, row["subject"]):
                        return self.send_json(403, {"error": "Akses ditolak."})
                    c.execute("DELETE FROM questions WHERE id=?", (qid,))
                    if row:
                        normalize_question_order(c, row["subject"], kelas_key_of(parse_json_safe(row["kelas"], ["Umum"])))
                return self.send_json(200, {"ok": True})

            if path.startswith("/api/results/"):
                if not is_staff(u):
                    return self.send_json(403, {"error": "Khusus Guru / Administrator."})
                aid = int(path.rsplit("/", 1)[1])
                with connect() as c:
                    row = c.execute("SELECT mapel FROM attempts WHERE id=?", (aid,)).fetchone()
                    if row and not self._can_manage_mapel(u, row["mapel"]):
                        return self.send_json(403, {"error": "Akses ditolak."})
                    c.execute("DELETE FROM attempts WHERE id=?", (aid,))
                return self.send_json(200, {"ok": True})

            return self.send_json(404, {"error": "Endpoint tidak ditemukan."})
        except Exception as e:
            return self.send_json(400, {"error": str(e)})

    def _insert_imported_questions(self, mapel: str, kelas_list: list[str], k_key: str, rows: list[dict]) -> int:
        with connect() as c:
            existing = c.execute("SELECT kelas, nomor_soal FROM questions WHERE subject=?", (mapel,)).fetchall()
            max_no = 0
            for r in existing:
                if kelas_key_of(parse_json_safe(r["kelas"], ["Umum"])) == k_key:
                    max_no = max(max_no, int(r["nomor_soal"] or 0))
            cur_no = max_no + 1
            count = 0
            for row in rows:
                tipe_raw = str(row.get(EXCEL_HEADERS[0]) or row.get("Tipe Soal") or row.get("Tipe") or "PG").upper().strip()
                if "ESSAY" in tipe_raw or "ESAI" in tipe_raw:
                    tipe = "Essay"
                elif "PGK" in tipe_raw:
                    tipe = "PGK"
                elif "JODOH" in tipe_raw:
                    tipe = "Menjodohkan"
                else:
                    tipe = "PG"
                teks = str(row.get(EXCEL_HEADERS[3]) or row.get("Pertanyaan") or "").strip()
                if not teks:
                    continue
                try:
                    bobot = float(row.get(EXCEL_HEADERS[2]) or row.get("Bobot") or 1)
                except Exception:
                    bobot = 1.0
                media_url = str(row.get(EXCEL_HEADERS[4]) or "").strip()
                media_soal = {"url": media_url, "type": detect_media_type(media_url)} if media_url else None
                opsi = {}
                opsi_media = {}
                pasangan = []
                kunci = ""
                raw_kunci = str(row.get(EXCEL_HEADERS[15]) or row.get("Kunci Jawaban") or row.get("Kunci") or "").strip()
                if tipe in ("PG", "PGK"):
                    for k in ("A", "B", "C", "D", "E"):
                        opsi[k] = str(row.get(f"Opsi {k}") or "").strip()
                        mu = str(row.get(f"Link Media Opsi {k} (URL Gambar)") or "").strip()
                        if mu:
                            opsi_media[k] = {"url": mu, "type": detect_media_type(mu)}
                    kunci = [x.strip().upper() for x in raw_kunci.split(",") if x.strip()] if tipe == "PGK" else raw_kunci.upper()
                elif tipe == "Menjodohkan":
                    opsi_kanan = {}
                    for i, k in enumerate(("A", "B", "C", "D", "E"), start=1):
                        val = str(row.get(f"Opsi {k}") or "").strip()
                        if val:
                            opsi_kanan[str(i)] = val
                    if raw_kunci:
                        for pair in raw_kunci.split(";"):
                            if "=" in pair:
                                kiri, kode = pair.split("=", 1)
                                kiri = kiri.strip()
                                kode = kode.strip()
                                if kiri:
                                    pasangan.append({"kiri": kiri, "kanan": opsi_kanan.get(kode, kode), "nomor_kanan": kode})
                    if not pasangan:
                        for k in ("A", "B", "C", "D", "E"):
                            val = str(row.get(f"Opsi {k}") or "").strip()
                            if val:
                                pasangan.append({"kiri": k, "kanan": val})
                else:
                    kunci = raw_kunci

                c.execute(
                    """
                    INSERT INTO questions(subject,grade,kelas,nomor_soal,type,prompt,media_soal,options,opsi_media,pasangan,answer,points,created_at,updated_at)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                    """,
                    (
                        mapel, ",".join(kelas_list), json.dumps(kelas_list, ensure_ascii=False),
                        cur_no, tipe, teks,
                        json.dumps(media_soal, ensure_ascii=False) if media_soal else None,
                        json.dumps(opsi, ensure_ascii=False),
                        json.dumps(opsi_media, ensure_ascii=False),
                        json.dumps(pasangan, ensure_ascii=False),
                        json.dumps(kunci, ensure_ascii=False),
                        bobot, now_iso(), now_iso(),
                    ),
                )
                cur_no += 1
                count += 1
            merge_academic_master(c, [mapel], [k for k in kelas_list if k != "Umum"])
            normalize_question_order(c, mapel, k_key)
        return count


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="CBT SMAICH Offline LAN Server")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--workers", type=int, default=256)
    args = parser.parse_args()
    init_db()
    print("=" * 56)
    print("  CBT SMAICH OFFLINE LAN — FULL FEATURE EDITION AKTIF")
    print("=" * 56)
    print(f"  Komputer server : http://localhost:{args.port}")
    print(f"  Perangkat LAN   : http://IP-KOMPUTER:{args.port}")
    print(f"  Thread workers  : {args.workers}")
    print(f"  Database SQLite : {DB}")
    print(f"  Media uploads   : {UPLOADS}")
    print("  Akun awal admin : admin / admin123")
    print("=" * 56)
    BoundedThreadingHTTPServer((args.host, args.port), Handler, max_workers=args.workers).serve_forever()
