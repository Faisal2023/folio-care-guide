from contextvars import ContextVar

actor = ContextVar("actor", default="worker")
import sqlite3, os, json
from pathlib import Path
from contextlib import contextmanager

root = Path(os.getenv("DATA", "data"))
root.mkdir(mode=0o700, parents=True, exist_ok=True)


@contextmanager
def db(write=False):
    c = sqlite3.connect(root / "folio.db", timeout=15)
    c.row_factory = sqlite3.Row
    try:
        c.execute("PRAGMA foreign_keys=ON")
        with c:
            if write:
                c.execute("BEGIN IMMEDIATE")
            yield c
    finally:
        c.close()


with db() as c:
    c.executescript(Path("schema.sql").read_text())


with db(True) as c:
    if "actor" not in {r[1] for r in c.execute("pragma table_info(events)")}:
        c.execute("alter table events add column actor text default 'legacy'")


def event(c, doc, action, details=None):
    c.execute(
        "insert into events(doc,action,details,actor) values(?,?,?,?)",
        (doc, action, json.dumps(details), actor.get()),
    )


def identity(d):
    if all((d["supplier_name"], d["invoice_number"])):
        return json.dumps(
            [
                " ".join(d[k].casefold().split())
                for k in ("supplier_name", "invoice_number")
            ]
        )


def content(d, text):
    return " ".join(str(v) for v in d.values() if v)[:500] + " " + text[:1500]
