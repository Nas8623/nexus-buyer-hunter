import re
import sqlite3
from pathlib import Path
import pandas as pd
from datetime import datetime, timezone
from nexus.scoring import score_buyer

import os
import io
import zipfile
# Storage: set DATABASE_URL (Postgres, e.g. Neon/Supabase) for the web version; otherwise a local SQLite file.
# For SQLite on a server with a disk, set NEXUS_DATA_DIR to that disk's path.
DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
USE_PG = DATABASE_URL.startswith(("postgres://", "postgresql://"))
_DATA_DIR = Path(os.getenv("NEXUS_DATA_DIR") or Path(__file__).resolve().parent.parent / "data")
DB_PATH = _DATA_DIR / "nexus.db"
if not USE_PG:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)


FIELDS = [
    "company","country","website","email","contact_person","buyer_type","product_interest",
    "hs_code","purchase_activity","last_activity_date","source","source_url","rfq_text","verified"
]

STATUSES = ["New", "Researching", "Contacted", "Replied", "Qualified", "Quoted", "Won", "Lost", "Do not contact"]
ACTIVITY_TYPES = ["Email sent", "Reply received", "Call / meeting", "Note", "Quote sent"]
DNC = "Do not contact"

# Common country spellings -> one canonical name, so "DE", "Deutschland" and "Germany" match.
COUNTRY_ALIASES = {
    "us": "united states", "usa": "united states", "u.s.": "united states", "u.s.a.": "united states",
    "united states of america": "united states", "america": "united states",
    "uk": "united kingdom", "u.k.": "united kingdom", "gb": "united kingdom", "great britain": "united kingdom",
    "england": "united kingdom",
    "de": "germany", "deutschland": "germany", "fr": "france", "it": "italy", "es": "spain",
    "nl": "netherlands", "holland": "netherlands", "ae": "united arab emirates", "uae": "united arab emirates",
    "sa": "saudi arabia", "ksa": "saudi arabia", "om": "oman", "au": "australia", "ca": "canada",
    "cn": "china", "prc": "china", "in": "india", "mx": "mexico", "br": "brazil", "tr": "turkey",
    "turkiye": "turkey", "türkiye": "turkey", "za": "south africa", "ng": "nigeria", "eg": "egypt",
    "pl": "poland", "pt": "portugal", "be": "belgium", "se": "sweden", "ch": "switzerland",
    "kr": "south korea", "korea": "south korea", "jp": "japan", "sg": "singapore",
}
LEGAL_SUFFIXES = r"(gmbh|ltd|limited|llc|inc|incorporated|corp|corporation|co|company|sa|srl|spa|bv|ag|plc|pty|fzco|fze|fzc|llp|lp)"


class _Conn:
    """Same small interface for SQLite and Postgres. SQL is written with ? placeholders."""
    def __init__(self):
        if USE_PG:
            import psycopg
            from psycopg.rows import dict_row
            self.raw = psycopg.connect(DATABASE_URL, row_factory=dict_row, connect_timeout=30)
        else:
            self.raw = sqlite3.connect(DB_PATH)
            self.raw.row_factory = sqlite3.Row

    def execute(self, sql, params=()):
        if USE_PG:
            sql = sql.replace("?", "%s")
        return self.raw.execute(sql, params)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        try:
            if exc_type is None:
                self.raw.commit()
            else:
                self.raw.rollback()
        finally:
            self.raw.close()
        return False


def connect():
    return _Conn()


def _df(c, sql, params=()):
    cur = c.execute(sql, params)
    cols = [d[0] for d in cur.description]
    return pd.DataFrame([tuple(dict(r).values()) for r in cur.fetchall()], columns=cols)


def _columns(c, table):
    # SQLite only (used for migrating v1.0 databases)
    return {r["name"] for r in c.execute(f"PRAGMA table_info({table})")}


def init_db():
    pk = "SERIAL PRIMARY KEY" if USE_PG else "INTEGER PRIMARY KEY AUTOINCREMENT"
    with connect() as c:
        c.execute(f"""
        CREATE TABLE IF NOT EXISTS buyers (
            id {pk},
            company TEXT NOT NULL,
            country TEXT, website TEXT, email TEXT, contact_person TEXT,
            buyer_type TEXT, product_interest TEXT, hs_code TEXT,
            purchase_activity TEXT, last_activity_date TEXT, source TEXT,
            source_url TEXT, rfq_text TEXT, verified INTEGER DEFAULT 0,
            lead_score INTEGER DEFAULT 0, lead_tier TEXT DEFAULT 'Cold',
            status TEXT DEFAULT 'New', created_at TEXT, updated_at TEXT,
            dedupe_key TEXT UNIQUE, domain TEXT DEFAULT ''
        )
        """)
        if not USE_PG and "domain" not in _columns(c, "buyers"):
            # Migration for databases created by v1.0
            c.execute("ALTER TABLE buyers ADD COLUMN domain TEXT DEFAULT ''")
            for r in c.execute("SELECT id, company, country, website FROM buyers").fetchall():
                c.execute("UPDATE buyers SET domain=? WHERE id=?", (_domain(r["website"]), r["id"]))
                try:  # move v1.0 keys (which included the website) to the new company+country key
                    c.execute("UPDATE buyers SET dedupe_key=? WHERE id=?", (_key(r["company"], r["country"]), r["id"]))
                except sqlite3.IntegrityError:
                    pass  # two old rows now collide; leave the old key, domain matching still applies
        c.execute(f"""
        CREATE TABLE IF NOT EXISTS activities (
            id {pk},
            buyer_id INTEGER NOT NULL REFERENCES buyers(id),
            type TEXT NOT NULL,
            note TEXT,
            created_at TEXT NOT NULL
        )
        """)
        c.execute("CREATE INDEX IF NOT EXISTS idx_buyers_country ON buyers(country)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_buyers_score ON buyers(lead_score)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_buyers_domain ON buyers(domain)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_activities_buyer ON activities(buyer_id)")


def _clean(v):
    if v is None:
        return ""
    try:
        if pd.isna(v):
            return ""
    except (TypeError, ValueError):
        pass
    return str(v).strip()


def _domain(website):
    d = _clean(website).lower()
    d = re.sub(r"^[a-z]+://", "", d).split("/")[0].split("?")[0]
    return re.sub(r"^www\.", "", d)


def _norm_country(country):
    c = re.sub(r"\s+", " ", _clean(country).lower())
    return COUNTRY_ALIASES.get(c, c)


def _norm_company(company):
    base = _clean(company).lower()
    base = re.sub(r"[^a-z0-9 ]+", " ", base)
    words = [w for w in base.split() if not re.fullmatch(LEGAL_SUFFIXES, w)]
    return "".join(words) or re.sub(r"[^a-z0-9]+", "", base)


def _key(company, country):
    return "|".join([_norm_company(company), _norm_country(country)])


def _prepare(df):
    if not isinstance(df, pd.DataFrame):
        df = pd.DataFrame(df)
    df = df.copy()
    df.columns = [str(c).strip().lower().replace(" ", "_") for c in df.columns]
    # Two headers that normalise to the same name (e.g. "Company" + "company"): keep the first.
    return df.loc[:, ~df.columns.duplicated()]


def _find_existing(c, key, domain):
    """Match by company+country first, then by website domain (a domain identifies one company)."""
    row = c.execute("SELECT id FROM buyers WHERE dedupe_key=?", (key,)).fetchone()
    if row:
        return row["id"]
    if domain:
        row = c.execute("SELECT id FROM buyers WHERE domain=? ORDER BY id LIMIT 1", (domain,)).fetchone()
        if row:
            return row["id"]
    return None


def log_activity(buyer_id, type_, note="", conn=None):
    now = datetime.now(timezone.utc).isoformat()
    sql = "INSERT INTO activities (buyer_id, type, note, created_at) VALUES (?,?,?,?)"
    if conn is not None:
        conn.execute(sql, (buyer_id, type_, note, now))
        return
    with connect() as c:
        c.execute(sql, (buyer_id, type_, note, now))


def upsert_buyers(df):
    """Import rows. Returns (new_count, updated_count, skipped_count)."""
    df = _prepare(df)
    now = datetime.now(timezone.utc).isoformat()
    new = updated = skipped = 0
    with connect() as c:
        for _, r in df.iterrows():
            item = {f: _clean(r.get(f, "")) for f in FIELDS}
            if not item["company"]:
                skipped += 1
                continue
            item["verified"] = 1 if item["verified"].lower() in ("1", "true", "yes", "verified") else 0
            key = _key(item["company"], item["country"])
            domain = _domain(item["website"])
            existing_id = _find_existing(c, key, domain)

            if existing_id is None:
                score, tier = score_buyer(item)
                c.execute("""
                INSERT INTO buyers (
                  company,country,website,email,contact_person,buyer_type,product_interest,hs_code,
                  purchase_activity,last_activity_date,source,source_url,rfq_text,verified,
                  lead_score,lead_tier,status,created_at,updated_at,dedupe_key,domain
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """, tuple(item[f] for f in FIELDS) + (score, tier, "New", now, now, key, domain))
                new += 1
            else:
                # Fill blanks only; never overwrite what is already stored, never touch status.
                cur = dict(c.execute("SELECT * FROM buyers WHERE id=?", (existing_id,)).fetchone())
                merged = {f: (cur.get(f) if cur.get(f) not in (None, "") else item[f]) for f in FIELDS}
                merged["verified"] = max(int(cur.get("verified") or 0), item["verified"])
                score, tier = score_buyer(merged)
                c.execute(f"""
                UPDATE buyers SET {",".join(f"{f}=?" for f in FIELDS)},
                  lead_score=?, lead_tier=?, domain=?, updated_at=? WHERE id=?
                """, tuple(merged[f] for f in FIELDS) + (score, tier, _domain(merged["website"]), now, existing_id))
                updated += 1
    return new, updated, skipped


def get_buyers(include_dnc=True):
    sql = "SELECT * FROM buyers"
    params = ()
    if not include_dnc:
        sql += " WHERE status != ?"
        params = (DNC,)
    sql += " ORDER BY lead_score DESC, updated_at DESC"
    with connect() as c:
        return _df(c, sql, params)


def get_stats():
    with connect() as c:
        total = c.execute("SELECT COUNT(*) AS n FROM buyers").fetchone()["n"]
        hot = c.execute("SELECT COUNT(*) AS n FROM buyers WHERE lead_tier='Hot' AND status!=?", (DNC,)).fetchone()["n"]
        verified = c.execute("SELECT COUNT(*) AS n FROM buyers WHERE verified=1").fetchone()["n"]
        followups = c.execute("SELECT COUNT(*) AS n FROM buyers WHERE status IN ('New','Contacted','Replied','Qualified')").fetchone()["n"]
        dnc = c.execute("SELECT COUNT(*) AS n FROM buyers WHERE status=?", (DNC,)).fetchone()["n"]
    return {"total": total, "hot": hot, "verified": verified, "followups": followups, "dnc": dnc}


def get_status(buyer_id):
    with connect() as c:
        row = c.execute("SELECT status FROM buyers WHERE id=?", (buyer_id,)).fetchone()
    return row["status"] if row else None


def update_status(buyer_id, status):
    with connect() as c:
        old = c.execute("SELECT status FROM buyers WHERE id=?", (buyer_id,)).fetchone()
        c.execute("UPDATE buyers SET status=?, updated_at=? WHERE id=?",
                  (status, datetime.now(timezone.utc).isoformat(), buyer_id))
        if old and old["status"] != status:
            log_activity(buyer_id, "Status change", f"{old['status']} → {status}", conn=c)


def add_activity(buyer_id, type_, note=""):
    """Log an interaction. Refuses 'Email sent' / 'Quote sent' for Do-not-contact buyers.
    Logging an email also moves a New/Researching buyer to Contacted; a reply moves Contacted to Replied."""
    status = get_status(buyer_id)
    if status == DNC and type_ in ("Email sent", "Quote sent", "Call / meeting"):
        raise ValueError("This buyer is marked 'Do not contact'. Change the status first if that was a mistake.")
    log_activity(buyer_id, type_, note)
    if type_ == "Email sent" and status in ("New", "Researching"):
        update_status(buyer_id, "Contacted")
    elif type_ == "Reply received" and status in ("New", "Researching", "Contacted"):
        update_status(buyer_id, "Replied")
    with connect() as c:
        c.execute("UPDATE buyers SET updated_at=? WHERE id=?", (datetime.now(timezone.utc).isoformat(), buyer_id))


def get_activities(buyer_id):
    with connect() as c:
        return _df(c, "SELECT created_at, type, note FROM activities WHERE buyer_id=? ORDER BY id DESC", (buyer_id,))


def backup_download():
    """Returns (data, filename, mime) for the backup button.
    SQLite: a consistent copy of the database file. Postgres: a zip of CSV files (buyers + activities)."""
    if USE_PG:
        with connect() as c:
            buyers = _df(c, "SELECT * FROM buyers ORDER BY id")
            acts = _df(c, "SELECT * FROM activities ORDER BY id")
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("buyers.csv", buyers.to_csv(index=False))
            z.writestr("activities.csv", acts.to_csv(index=False))
        return buf.getvalue(), "nexus_backup.zip", "application/zip"
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / "backup.db"
        src = sqlite3.connect(DB_PATH)
        dst = sqlite3.connect(target)
        with dst:
            src.backup(dst)
        src.close(); dst.close()
        return target.read_bytes(), "nexus_backup.db", "application/octet-stream"
