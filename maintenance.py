"""Host-only offline backup verification and retention. Stop the API and workers first."""

import argparse, hashlib, sqlite3, os, re
from pathlib import Path


def check(documents, accounts, revoke=False):
    for path in (documents / "folio.db", accounts / "accounts.sqlite"):
        if not path.is_file():
            raise RuntimeError("Missing database")
        c = sqlite3.connect(path)
        try:
            if (
                c.execute("pragma integrity_check").fetchall() != [("ok",)]
                or c.execute("pragma foreign_key_check").fetchone()
            ):
                raise RuntimeError("Database verification failed")
            if path.name == "folio.db":
                for doc, name, digest in c.execute(
                    "select id,name,digest from documents"
                ):
                    if not re.fullmatch("[a-f0-9]{32}", doc):
                        raise ValueError("Invalid ID")
                    with (documents / (doc + Path(name).suffix.lower())).open(
                        "rb"
                    ) as stream:
                        if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
                            raise RuntimeError("Original differs from stored digest")
                print(
                    "Verified documents",
                    c.execute("select count(*) from documents").fetchone()[0],
                )
            else:
                print(
                    "Verified users",
                    c.execute("select count(*) from users").fetchone()[0],
                )
                if revoke:
                    with c:
                        c.execute("delete from sessions")
        finally:
            c.close()


def expire(days, apply):
    from store import db, root

    if days < 1:
        raise ValueError("Retention must be at least one day")
    with db(True) as c:
        targets = c.execute(
            "select id,name from documents where state in ('complete','failed') and created<datetime('now',?)",
            ("-" + str(days) + " days",),
        ).fetchall()
        print("Expired documents", len(targets))
        if not apply:
            return
        c.execute("pragma secure_delete=on")
        c.execute("create table if not exists removals (filename text primary key)")
        for doc, name in targets:
            if not re.fullmatch("[a-f0-9]{32}", doc):
                raise ValueError("Invalid ID")
            c.execute(
                "insert into removals values (?)", (doc + Path(name).suffix.lower(),)
            )
            c.execute("delete from events where doc=?", (doc,))
            c.execute("delete from documents where id=?", (doc,))
    with db(True) as c:
        for (filename,) in c.execute("select filename from removals").fetchall():
            if not re.fullmatch(r"[a-f0-9]{32}\.[a-z0-9]+", filename):
                raise ValueError("Invalid filename")
            (root / filename).unlink(missing_ok=True)
            c.execute("delete from removals where filename=?", (filename,))
    with db() as c:
        c.execute("pragma wal_checkpoint(truncate)")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["check", "restore-check", "expire"])
    parser.add_argument("--days", type=int)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    if args.action == "expire":
        if not args.days:
            parser.error("Set --days")
        expire(args.days, args.apply)
    else:
        data = Path(os.getenv("DATA", "data"))
        check(
            data,
            Path(os.getenv("AUTH_DATA", str(data / "auth"))),
            args.action == "restore-check",
        )
