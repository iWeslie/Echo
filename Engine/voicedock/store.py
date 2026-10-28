"""Engine-owned SQLite persistence. Paths never derive from untrusted names."""

import json
import os
import sqlite3
import uuid
from pathlib import Path
from datetime import datetime, timezone

def default_root():
    # The app always passes VOICEDOCK_DATA. A source checkout run without it
    # uses the repository's isolated DevAssets/, never the installed app's data.
    checkout = Path(__file__).resolve().parents[2]
    if (checkout / "Engine").is_dir() and (checkout / "VoiceDock").is_dir():
        return checkout / "DevAssets"
    return Path.home() / "Library/Application Support/VoiceDock"


ROOT = Path(os.getenv("VOICEDOCK_DATA", str(default_root())))
ROOT.mkdir(parents=True, exist_ok=True)
def ensure_layout(root):
    for folder in ["projects", "voices", "models", "logs", "exports"]:
        path = root / folder
        # An unplugged external project drive must not prevent local speech.
        if not path.is_symlink(): path.mkdir(exist_ok=True)

ensure_layout(ROOT)


def uid(prefix):
    return prefix + "_" + uuid.uuid4().hex[:16]


def now():
    return datetime.now(timezone.utc).isoformat()


def connect(path=None):
    db = sqlite3.connect(path or ROOT / "history.sqlite", timeout=30)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode=WAL")
    return db


with connect() as db:
    db.executescript("""
    CREATE TABLE IF NOT EXISTS projects(id TEXT PRIMARY KEY, name TEXT, created_at TEXT);
    CREATE TABLE IF NOT EXISTS voices(id TEXT PRIMARY KEY, data TEXT);
    CREATE TABLE IF NOT EXISTS history(id TEXT PRIMARY KEY, text TEXT, app TEXT, created_at TEXT, latency REAL);
    CREATE TABLE IF NOT EXISTS metrics(id TEXT PRIMARY KEY, data TEXT, created_at TEXT);
    """)
    if "raw_text" not in {r[1] for r in db.execute("PRAGMA table_info(history)")}:
        db.execute("ALTER TABLE history ADD COLUMN raw_text TEXT DEFAULT ''")


def project_db(pid):
    if not pid.startswith("project_") or not pid[8:].isalnum():
        raise ValueError("Invalid project ID")
    path = ROOT / "projects" / pid
    if not path.exists():
        raise FileNotFoundError("项目不可访问；若位于外置磁盘，请先连接该磁盘")
    db = connect(path / "project.sqlite")
    columns = {r[1] for r in db.execute("PRAGMA table_info(candidates)")}
    for name, declaration in {"start_sample": "INTEGER", "end_sample": "INTEGER", "subtitle_text": "TEXT DEFAULT ''", "subtitle_difference": "REAL", "deleted": "INTEGER DEFAULT 0", "verification_state": "TEXT DEFAULT ''"}.items():
        if name not in columns:
            db.execute(f"ALTER TABLE candidates ADD COLUMN {name} {declaration}")
    db.commit()
    return db


def create_project(name):
    pid = uid("project")
    path = ROOT / "projects" / pid
    path.mkdir()
    with connect(path / "project.sqlite") as db:
        db.executescript("""
        CREATE TABLE media(id TEXT PRIMARY KEY, path TEXT, data TEXT);
        CREATE TABLE candidates(id TEXT PRIMARY KEY, media_id TEXT, start_ms INTEGER, end_ms INTEGER,
          speaker_cluster TEXT DEFAULT '', text TEXT DEFAULT '', text_conf REAL DEFAULT 0,
          embedding TEXT DEFAULT '[]', dur_s REAL, snr_db REAL DEFAULT 0, clip_ratio REAL DEFAULT 0,
          lufs REAL DEFAULT -70, accomp_ratio REAL DEFAULT 0, overlap INTEGER DEFAULT 0,
          status TEXT DEFAULT 'pending', score REAL DEFAULT 0, tags TEXT DEFAULT '[]', seed INTEGER DEFAULT 0, deleted INTEGER DEFAULT 0);
        CREATE TABLE jobs(id TEXT PRIMARY KEY, data TEXT);
        """)
    record = dict(id=pid, name=name.strip() or "未命名项目", created_at=now())
    with connect() as db:
        db.execute("INSERT INTO projects VALUES(:id,:name,:created_at)", record)
    return record


def rows(db, query, args=()):
    return [dict(r) for r in db.execute(query, args).fetchall()]


def voices():
    with connect() as db:
        return [json.loads(r[0]) for r in db.execute("SELECT data FROM voices")]


def voice(vid):
    with connect() as db:
        r = db.execute("SELECT data FROM voices WHERE id=?", (vid,)).fetchone()
    if not r:
        raise ValueError("请先创建或导入音色")
    return json.loads(r[0])


def save_voice(data):
    with connect() as db:
        db.execute(
            "INSERT OR REPLACE INTO voices VALUES(?,?)",
            (data["id"], json.dumps(data, ensure_ascii=False)),
        )
    return data
