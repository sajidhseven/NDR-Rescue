"""Durable single-instance store. Connections are short-lived; WAL allows concurrent reads."""
import sqlite3, hashlib, json, os, time, uuid
from contextlib import contextmanager
from cryptography.fernet import Fernet
from pathlib import Path

class Store:
    def __init__(self, path):
        self.path=Path(path)
        self.path.parent.mkdir(parents=True,exist_ok=True)
        keypath=self.path.parent/"encryption.key"
        try:
            fd=os.open(keypath,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
            with os.fdopen(fd,"wb") as f: f.write(Fernet.generate_key())
        except FileExistsError: pass
        self.cipher=Fernet(keypath.read_bytes())
        with self.db() as c:
            c.executescript("""
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS tenants(id TEXT PRIMARY KEY,key_cipher TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS conversations(
              id TEXT PRIMARY KEY, tenant TEXT NOT NULL, awb TEXT NOT NULL, ndr_id TEXT NOT NULL,
              reason TEXT NOT NULL, brand TEXT NOT NULL, lang TEXT NOT NULL, city TEXT NOT NULL,
              state TEXT NOT NULL, created REAL NOT NULL, updated REAL NOT NULL,
              due REAL, reminded INTEGER NOT NULL DEFAULT 0, proposed TEXT, pending_details TEXT,
              outcome TEXT, resolved REAL, replied INTEGER NOT NULL DEFAULT 0,
              UNIQUE(tenant,ndr_id), FOREIGN KEY(tenant) REFERENCES tenants(id));
            CREATE INDEX IF NOT EXISTS c_awb ON conversations(tenant,awb);
            CREATE TABLE IF NOT EXISTS messages(id INTEGER PRIMARY KEY AUTOINCREMENT,cid TEXT NOT NULL,role TEXT NOT NULL,text TEXT NOT NULL,ts REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS timeline(id INTEGER PRIMARY KEY AUTOINCREMENT,cid TEXT NOT NULL,kind TEXT NOT NULL,detail TEXT NOT NULL,ts REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS actions(id TEXT PRIMARY KEY,cid TEXT NOT NULL,kind TEXT NOT NULL,payload TEXT NOT NULL,status TEXT NOT NULL,
                attempts INTEGER NOT NULL DEFAULT 0,created REAL NOT NULL,updated REAL NOT NULL,last_error TEXT, next_try REAL);
            CREATE UNIQUE INDEX IF NOT EXISTS one_inflight ON actions(cid) WHERE status IN ('pending','uncertain');
            CREATE TABLE IF NOT EXISTS rate(tenant TEXT NOT NULL,ts REAL NOT NULL);
            CREATE INDEX IF NOT EXISTS rate_lookup ON rate(tenant,ts);
            CREATE TABLE IF NOT EXISTS inbound_ids(cid TEXT NOT NULL,msgid TEXT NOT NULL,reply TEXT,PRIMARY KEY(cid,msgid));
            CREATE TABLE IF NOT EXISTS sync(tenant TEXT PRIMARY KEY,last_success REAL,last_error TEXT);
            """)
        os.chmod(self.path,0o600)
    @contextmanager
    def db(self):
        c=sqlite3.connect(self.path,timeout=30)
        c.row_factory=sqlite3.Row
        c.execute("PRAGMA foreign_keys=ON")
        try:
            yield c
            c.commit()
        except BaseException:
            c.rollback(); raise
        finally: c.close()
    def tenant(self,key):
        ident=hashlib.sha256(key.encode()).hexdigest()
        with self.db() as c:
            c.execute("INSERT OR IGNORE INTO tenants VALUES (?,?)",(ident,self.cipher.encrypt(key.encode()).decode()))
        return ident
    def key(self,tenant):
        with self.db() as c: row=c.execute("SELECT key_cipher FROM tenants WHERE id=?",(tenant,)).fetchone()
        if row is None: raise KeyError("unknown tenant")
        return self.cipher.decrypt(row["key_cipher"].encode()).decode()
    def one(self,sql,args=()):
        with self.db() as c:
            r=c.execute(sql,args).fetchone()
            return dict(r) if r else None
    def all(self,sql,args=()):
        with self.db() as c: return [dict(r) for r in c.execute(sql,args)]
    def execute(self,sql,args=()):
        with self.db() as c: return c.execute(sql,args).rowcount
    def snapshot(self,cid):
        return self.one("SELECT * FROM conversations WHERE id=?",(cid,))
    def add_msg(self,cid,role,text,now=None):
        self.execute("INSERT INTO messages(cid,role,text,ts) VALUES (?,?,?,?)",(cid,role,text,time.time() if now is None else now))
    def event(self,cid,kind,detail="",now=None):
        self.execute("INSERT INTO timeline(cid,kind,detail,ts) VALUES (?,?,?,?)",(cid,kind,detail,time.time() if now is None else now))
    def messages(self,cid):
        return self.all("SELECT role,text,ts FROM messages WHERE cid=? ORDER BY id",(cid,))
    def rate_wait(self,tenant,now):
        with self.db() as c:
            c.execute("BEGIN IMMEDIATE")
            c.execute("DELETE FROM rate WHERE ts<=?",(now-60,))
            rows=c.execute("SELECT ts FROM rate WHERE tenant=? ORDER BY ts",(tenant,)).fetchall()
            if len(rows)>=30: return max(.01,rows[0]["ts"]+60-now)
            c.execute("INSERT INTO rate VALUES (?,?)",(tenant,now))
        return 0
