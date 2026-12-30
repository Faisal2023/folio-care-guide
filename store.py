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


def event(c, doc, action, details=None):
    c.execute(
        "insert into events(doc,action,details) values(?,?,?)",
        (doc, action, json.dumps(details)),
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
