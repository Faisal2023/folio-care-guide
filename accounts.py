"""Account administration is host-only. No self-registration or default password."""

import argparse, getpass, hashlib, hmac, os, re, secrets, sqlite3, time, threading
from contextlib import contextmanager
from pathlib import Path

directory = Path(os.environ.get("AUTH_DATA", os.getenv("DATA", "data") + "/auth"))
directory.mkdir(mode=0o700, parents=True, exist_ok=True)
roles = ("admin", "reviewer", "viewer")
slots = threading.BoundedSemaphore(3)


@contextmanager
def authdb():
    c = sqlite3.connect(directory / "accounts.sqlite", timeout=10)
    c.row_factory = sqlite3.Row
    try:
        with c:
            yield c
    finally:
        c.close()


with authdb() as c:
    c.executescript("""
 PRAGMA journal_mode=WAL;
 CREATE TABLE IF NOT EXISTS users(name TEXT PRIMARY KEY,role TEXT NOT NULL,salt BLOB,verifier BLOB,enabled INTEGER DEFAULT 1);
 CREATE TABLE IF NOT EXISTS sessions(token BLOB PRIMARY KEY,name TEXT,created INTEGER,last_seen INTEGER);
 CREATE INDEX IF NOT EXISTS session_user ON sessions(name);
 CREATE TABLE IF NOT EXISTS counters(bucket TEXT PRIMARY KEY,expires INTEGER,hits INTEGER);
 CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY,at TEXT DEFAULT CURRENT_TIMESTAMP,actor TEXT,action TEXT,reference TEXT);
 """)


def audit(c, user, action, reference=""):
    c.execute(
        "insert into audit(actor,action,reference) values (?,?,?)",
        (user, action, reference),
    )


def derive(password, salt):
    return hashlib.scrypt(
        password.encode(), salt=salt, n=2**15, r=8, p=3, maxmem=64 * 1024**2
    )


def put(name, password, role):
    if not re.fullmatch("[a-z0-9][a-z0-9._-]{2,63}", name) or role not in roles:
        raise ValueError("Invalid username or role")
    if not 15 <= len(password) <= 128 or not password.strip():
        raise ValueError("Use a unique password of 15–128 characters")
    salt = secrets.token_bytes(16)
    verifier = derive(password, salt)
    with authdb() as c:
        c.execute(
            "insert or replace into users values(?,?,?,?,1)",
            (name, role, salt, verifier),
        )
        c.execute("delete from sessions where name=?", (name,))
        audit(c, "host", "account set " + role, name)


def disable(name):
    with authdb() as c:
        if not c.execute("update users set enabled=0 where name=?", (name,)).rowcount:
            raise ValueError("Unknown user")
        c.execute("delete from sessions where name=?", (name,))
        audit(c, "host", "disabled", name)


def permit(bucket, limit, period=60, cost=1):
    now = int(time.time())
    with authdb() as c:
        c.execute("delete from counters where expires<=?", (now,))
        row = c.execute(
            """insert into counters values(?,?,?) on conflict(bucket)
   do update set hits=hits+excluded.hits returning hits""",
            (bucket, now + period, cost),
        ).fetchone()
        return row[0] <= limit


def digest(token):
    return hashlib.sha256(token.encode()).digest()


def authenticate(name, password):
    if not slots.acquire(blocking=False):
        raise BlockingIOError()
    try:
        with authdb() as c:
            row = c.execute("select * from users where name=?", (name,)).fetchone()
        computed = derive(password, row["salt"] if row else bytes(16))
        with authdb() as c:
            c.execute("BEGIN IMMEDIATE")
            current = c.execute("select * from users where name=?", (name,)).fetchone()
            if (
                not current
                or not current["enabled"]
                or not hmac.compare_digest(computed, current["verifier"])
            ):
                audit(c, name, "login rejected")
                return
            token = secrets.token_urlsafe(32)
            c.execute(
                "delete from sessions where created<=unixepoch()-28800 or last_seen<=unixepoch()-1800"
            )
            c.execute(
                "insert into sessions values(?,?,unixepoch(),unixepoch())",
                (digest(token), name),
            )
            audit(c, name, "login")
            return token, current["role"]
    finally:
        slots.release()


def session(token, touch=True):
    if not token or len(token) > 128:
        return
    key = digest(token)
    with authdb() as c:
        row = c.execute(
            """select name,role,last_seen from sessions join users using(name)
   where token=? and enabled=1 and created>unixepoch()-28800 and last_seen>unixepoch()-1800""",
            (key,),
        ).fetchone()
        if row:
            if touch and time.time() - row["last_seen"] > 60:
                c.execute(
                    "update sessions set last_seen=unixepoch() where token=?", (key,)
                )
            return dict(name=row["name"], role=row["role"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["set", "disable", "list"])
    parser.add_argument("name", nargs="?")
    parser.add_argument("--role", choices=roles)
    args = parser.parse_args()
    if args.action == "set":
        if not args.name or not args.role:
            parser.error("Provide a username and --role")
        password = getpass.getpass("New password: ")
        if password != getpass.getpass("Confirm password: "):
            parser.error("Passwords differ")
        put(args.name, password, args.role)
    elif args.action == "disable":
        disable(args.name)
    else:
        with authdb() as c:
            for row in c.execute("select name,role,enabled from users order by name"):
                print(*row)
