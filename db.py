"""Wave Chat database — apsw/SQLite with WAL mode."""

import apsw, os, secrets, time

DB_PATH = os.environ.get("DB_PATH", "data/wave.db")
os.makedirs(os.path.dirname(DB_PATH) or ".", exist_ok=True)

db = apsw.Connection(DB_PATH)
db.execute("PRAGMA journal_mode=WAL")
db.execute("PRAGMA synchronous=NORMAL")
db.execute("PRAGMA busy_timeout=5000")
db.execute("PRAGMA cache_size=-64000")
db.execute("PRAGMA foreign_keys=ON")

# ── Schema ────────────────────────────────────────────────────

db.execute("""CREATE TABLE IF NOT EXISTS messages(
    id   TEXT PRIMARY KEY,
    user TEXT NOT NULL,
    text TEXT NOT NULL DEFAULT '',
    ts   REAL NOT NULL,
    edited INTEGER NOT NULL DEFAULT 0)""")

db.execute("""CREATE TABLE IF NOT EXISTS files(
    id         TEXT PRIMARY KEY,
    message_id TEXT NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
    name       TEXT NOT NULL,
    type       TEXT NOT NULL,
    size       INTEGER NOT NULL,
    data       BLOB NOT NULL)""")

db.execute("""CREATE TABLE IF NOT EXISTS reactions(
    message_id TEXT NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
    emoji      TEXT NOT NULL,
    user       TEXT NOT NULL,
    PRIMARY KEY (message_id, emoji, user))""")

db.execute("CREATE INDEX IF NOT EXISTS idx_messages_ts ON messages(ts)")
db.execute("CREATE INDEX IF NOT EXISTS idx_files_msg ON files(message_id)")
db.execute("CREATE INDEX IF NOT EXISTS idx_reactions_msg ON reactions(message_id)")

# ── Config ────────────────────────────────────────────────────

MAX_MESSAGES = 200

# ── Messages ──────────────────────────────────────────────────

def new_id():
    return secrets.token_urlsafe(8)

def file_id():
    return secrets.token_urlsafe(12)

def add_message(user, text, file=None):
    """Insert a message, optionally with a file attachment.

    file: dict(name, type, size, data) where data is raw bytes.
    Returns the message id.
    """
    mid = new_id()
    ts = time.time()
    db.execute("INSERT INTO messages(id, user, text, ts) VALUES(?,?,?,?)",
               (mid, user, text, ts))
    if file:
        fid = file_id()
        db.execute(
            "INSERT INTO files(id, message_id, name, type, size, data) VALUES(?,?,?,?,?,?)",
            (fid, mid, file["name"], file["type"], file["size"], file["data"]))
    _enforce_limit()
    return mid

def _enforce_limit():
    """Keep only the most recent MAX_MESSAGES messages."""
    count = db.execute("SELECT count(*) FROM messages").fetchone()[0]
    if count > MAX_MESSAGES:
        excess = count - MAX_MESSAGES
        db.execute("""DELETE FROM messages WHERE id IN (
            SELECT id FROM messages ORDER BY ts ASC LIMIT ?)""", (excess,))

def get_messages():
    """Return all messages ordered by time, with file and reaction data."""
    rows = db.execute(
        "SELECT id, user, text, ts, edited FROM messages ORDER BY ts").fetchall()
    messages = []
    for r in rows:
        mid = r[0]
        m = dict(id=mid, user=r[1], text=r[2], ts=r[3], edited=bool(r[4]))
        # File
        f = db.execute(
            "SELECT id, name, type, size FROM files WHERE message_id=?",
            (mid,)).fetchone()
        m["file"] = dict(id=f[0], name=f[1], type=f[2], size=f[3]) if f else None
        # Reactions: {emoji: set(users)}
        rxns = {}
        for emoji, user in db.execute(
                "SELECT emoji, user FROM reactions WHERE message_id=?", (mid,)):
            rxns.setdefault(emoji, set()).add(user)
        m["reactions"] = rxns
        messages.append(m)
    return messages

def get_message(mid):
    """Return a single message dict or None."""
    r = db.execute(
        "SELECT id, user, text, ts, edited FROM messages WHERE id=?",
        (mid,)).fetchone()
    if not r: return None
    m = dict(id=r[0], user=r[1], text=r[2], ts=r[3], edited=bool(r[4]))
    f = db.execute(
        "SELECT id, name, type, size FROM files WHERE message_id=?",
        (mid,)).fetchone()
    m["file"] = dict(id=f[0], name=f[1], type=f[2], size=f[3]) if f else None
    rxns = {}
    for emoji, user in db.execute(
            "SELECT emoji, user FROM reactions WHERE message_id=?", (mid,)):
        rxns.setdefault(emoji, set()).add(user)
    m["reactions"] = rxns
    return m

def delete_message(mid, user):
    """Delete a message if owned by user. Returns True if deleted."""
    r = db.execute("SELECT user FROM messages WHERE id=?", (mid,)).fetchone()
    if not r or r[0] != user: return False
    db.execute("DELETE FROM messages WHERE id=?", (mid,))
    return True

def edit_message(mid, user, text):
    """Edit a message's text if owned by user. Returns True if edited."""
    r = db.execute("SELECT user FROM messages WHERE id=?", (mid,)).fetchone()
    if not r or r[0] != user: return False
    db.execute("UPDATE messages SET text=?, edited=1 WHERE id=?", (text, mid))
    return True

def toggle_reaction(mid, emoji, user):
    """Toggle a reaction. Returns True if added, False if removed."""
    existing = db.execute(
        "SELECT 1 FROM reactions WHERE message_id=? AND emoji=? AND user=?",
        (mid, emoji, user)).fetchone()
    if existing:
        db.execute(
            "DELETE FROM reactions WHERE message_id=? AND emoji=? AND user=?",
            (mid, emoji, user))
        return False
    db.execute(
        "INSERT INTO reactions(message_id, emoji, user) VALUES(?,?,?)",
        (mid, emoji, user))
    return True

# ── Files ─────────────────────────────────────────────────────

def get_file(fid):
    """Return file metadata + raw bytes, or None."""
    r = db.execute(
        "SELECT id, name, type, size, data FROM files WHERE id=?",
        (fid,)).fetchone()
    if not r: return None
    return dict(id=r[0], name=r[1], type=r[2], size=r[3], data=r[4])
