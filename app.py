import os, json, shutil, hashlib, uuid
from pathlib import Path
from fastapi import FastAPI, HTTPException, UploadFile, Query, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from intelligence import Invoice, validate, embed, compare, np
from pipeline import extensions
from store import root, db, event, identity, content

from security import install, scan, scanner, scanner_version
from accounts import permit, authdb, audit
from store import actor

app = FastAPI(
    title="Folio", docs_url=None, redoc_url=None, openapi_url="/api/openapi.json"
)


install(app)


@app.get("/health")
def health():
    with db() as c:
        c.execute("select 1")
    return {"status": "ok"}


@app.get("/api/operations")
def operations(request: Request):
    if request.state.user["role"] != "admin":
        raise HTTPException(403, "Administrator only")
    with db() as c:
        states = dict(c.execute("select state,count(*) from documents group by state"))
        lag = c.execute(
            "select coalesce(max(unixepoch()-unixepoch(created)),0) from documents where state='queued'"
        ).fetchone()[0]
        stale = c.execute(
            "select count(*) from documents where state='processing' and heartbeat < unixepoch()-300"
        ).fetchone()[0]
    try:
        version = scanner_version() if scanner else None
    except (OSError, ValueError):
        raise HTTPException(503, "Scanner unavailable or signatures stale")
    return dict(
        states=states,
        oldest_queued_seconds=lag,
        expired_leases=stale,
        free_bytes=shutil.disk_usage(root).free,
        scanner=version,
    )


@app.post("/api/documents", status_code=202)
def upload(files: list[UploadFile], combine: bool = False):
    if not 1 <= len(files) <= 20:
        raise HTTPException(400, "Select 1–20 files")
    user = actor.get()
    if not permit("uploads:" + user, 120, 60, len(files)):
        raise HTTPException(429, "Too many files")
    incoming = sum(f.size or 0 for f in files)
    if not permit("bytes:" + user, 2 * 1024**3, 3600, incoming):
        raise HTTPException(429, "Hourly upload quota exceeded")
    if shutil.disk_usage(root).free < incoming + 512 * 1024**2:
        raise HTTPException(507, "Insufficient space")
    paths = []
    jobs = []
    try:
        for f in files:
            name = Path(f.filename or "").name
            ext = Path(name).suffix[1:].lower()
            if (
                ext not in extensions
                or len(name) > 200
                or not f.size
                or f.size > 100 * 1024**2
            ):
                raise HTTPException(400, "Unsupported, empty or oversized file")
            if any(ord(x) < 32 or ord(x) == 127 for x in name):
                raise HTTPException(400, "Invalid name")
            head = f.file.read(8192)
            f.file.seek(0)
            signatures = {
                "pdf": b"%PDF-",
                "jpg": b"\xff\xd8",
                "jpeg": b"\xff\xd8",
                "png": b"\x89PNG\r\n\x1a\n",
                "xlsx": b"PK\x03\x04",
                "xls": b"\xd0\xcf\x11\xe0",
                "tif": (b"II*\x00", b"MM\x00*"),
                "tiff": (b"II*\x00", b"MM\x00*"),
            }
            if (ext == "csv" and b"\x00" in head) or (
                ext != "csv" and not head.startswith(signatures[ext])
            ):
                raise HTTPException(400, "Invalid file signature")
            try:
                scan(f.file)
            except HTTPException as exc:
                with authdb() as audit_db:
                    audit(audit_db, user, "scan rejected", str(exc.status_code))
                raise
            doc = uuid.uuid4().hex
            path = root / (doc + "." + ext)
            h = hashlib.sha256()
            with path.open("xb") as out:
                paths.append(path)
                while chunk := f.file.read(1024**2):
                    out.write(chunk)
                    h.update(chunk)
            jobs.append((doc, name, f.size, h.hexdigest()))
        with db(True) as c:
            stored = c.execute(
                "select coalesce(sum(size),0) from documents"
            ).fetchone()[0]
            if stored + incoming > int(os.getenv("STORAGE_LIMIT_GIB", "50")) * 1024**3:
                raise HTTPException(507, "Storage quota exceeded")
            c.executemany(
                "insert into documents(id,name,size,digest) values(?,?,?,?)", jobs
            )
            for j in jobs:
                if combine and Path(j[1]).suffix.lower() == ".pdf":
                    c.execute("insert into combined values(?)", (j[0],))
                event(c, j[0], "queued")
    except Exception:
        for p in paths:
            p.unlink(missing_ok=True)
        raise
    return [j[0] for j in jobs]


summary = """select id,name,size,created,state,done,units,error,
 (select count(*) from records where doc=d.id) as count,
 case when state='complete' then (select count(*) from reviewed where doc=d.id and (errors!='[]' or duplicate)) else 0 end as issues
 from documents d"""


@app.get("/api/documents")
def documents(
    q: str = Query("", max_length=200),
    semantic: bool = False,
    status: str = "",
    offset: int = Query(0, ge=0),
):
    with db() as c:
        scores = {}
        matches = {}
        where = ""
        params = []
        if q and semantic:
            v = embed([q])[0]
            for doc, vec, rid in c.execute(
                "select doc,vector,records.id from records join documents on documents.id=doc where state='complete'"
            ):
                score = float(v @ np.frombuffer(vec, dtype="float32"))
                if score > scores.get(doc, -1):
                    scores[doc] = score
                    matches[doc] = rid
            scores = {
                k: v
                for k, v in sorted(scores.items(), key=lambda i: -i[1])[:100]
                if v >= 0.2
            }
            where = " where id in (" + ",".join("?" for _ in scores) + ")"
            params = list(scores)
        elif q:
            matches = dict(
                c.execute(
                    "select doc,min(id) from records where instr(lower(raw),lower(?)) or instr(lower(data),lower(?)) group by doc",
                    (q, q),
                )
            )
            where = " where instr(lower(name),lower(?)) or id in (select value from json_each(?))"
            params = [q, json.dumps(list(matches))]
        rows = [
            dict(r)
            for r in c.execute(
                summary + where + " order by created desc,rowid desc", params
            )
        ]
        if scores:
            rows.sort(key=lambda r: -scores[r["id"]])
        for r in rows:
            r["status"] = "review" if r["issues"] else r["state"]
            if scores:
                r["score"] = round(scores[r["id"]], 3)
        counts = {
            s: sum(r["status"] in group for r in rows)
            for s, group in [
                ("review", ["review"]),
                ("complete", ["complete"]),
                ("active", ["queued", "processing"]),
                ("failed", ["failed"]),
            ]
        }
        if status:
            rows = [
                r
                for r in rows
                if r["status"] == status
                or status == "active"
                and r["status"] in ("queued", "processing")
            ]
        for r in rows[offset : offset + 30]:
            if r["id"] in matches:
                r["index"] = c.execute(
                    "select count(*) from records where doc=? and id<?",
                    (r["id"], matches[r["id"]]),
                ).fetchone()[0]
        return dict(items=rows[offset : offset + 30], total=len(rows), counts=counts)


def record(row):
    if not row:
        raise HTTPException(404, "Record unavailable")
    r = dict(row)
    r.pop("vector")
    r.pop("identity")
    for k in ["data", "notes", "errors"]:
        r[k] = json.loads(r[k])
    if r["duplicate"]:
        r["errors"].append("Duplicate supplier and invoice number")
    return r


@app.get("/api/documents/{doc}")
def result(doc: str, index: int = Query(0, ge=0)):
    with db() as c:
        row = c.execute(summary + " where id=?", (doc,)).fetchone()
        if not row:
            raise HTTPException(404, "Unknown document")
        d = dict(row)
        d["history"] = [
            dict(r)
            for r in c.execute(
                "select created,action,actor,details from events where doc=? order by id desc limit 50",
                (doc,),
            )
        ]
        if d["state"] == "complete":
            d["record"] = record(
                c.execute(
                    "select * from reviewed where doc=? order by id limit 1 offset ?",
                    (doc, index),
                ).fetchone()
            )
        return d


def checked_file(doc, failed=False):
    with db() as c:
        row = c.execute(
            "select name,digest,state from documents where id=?", (doc,)
        ).fetchone()
    if not row:
        raise HTTPException(404, "Unknown document")
    if failed and row["state"] != "failed":
        raise HTTPException(409, "Only failed jobs can retry")
    path = root / (doc + Path(row["name"]).suffix.lower())
    try:
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != row["digest"]:
                raise HTTPException(409, "File integrity check failed")
            stream.seek(0)
            scan(stream)
    except OSError:
        raise HTTPException(503, "Original unavailable")
    return path, row["name"]


@app.post("/api/documents/{doc}/retry", status_code=202)
def retry(doc: str):
    checked_file(doc, True)
    with db(True) as c:
        if not c.execute(
            "update documents set state='queued',error=null,attempt=0,lease=null,done=0,units=0 where id=? and state='failed'",
            (doc,),
        ).rowcount:
            raise HTTPException(409, "Only failed jobs can retry")
        event(c, doc, "retry")
    return {"state": "queued"}


class Edit(BaseModel):
    data: Invoice
    revision: int


def get(c, rid):
    return record(
        c.execute(
            "select * from reviewed where id=? and doc in (select id from documents where state='complete')",
            (rid,),
        ).fetchone()
    )


@app.put("/api/records/{rid}")
def correct(rid: int, edit: Edit):
    d = edit.data.model_dump()
    with db() as c:
        old = get(c, rid)
    vector = embed([content(d, old["raw"])])[0].tobytes()
    with db(True) as c:
        if not c.execute(
            "update records set data=?,notes='[]',errors=?,identity=?,vector=?,revision=revision+1 where id=? and revision=?",
            (
                json.dumps(d),
                json.dumps(validate(d)),
                identity(d),
                vector,
                rid,
                edit.revision,
            ),
        ).rowcount:
            raise HTTPException(409, "Record changed. Reopen to refresh.")
        event(c, old["doc"], "reviewed", dict(id=rid, before=old["data"], after=d))
        return get(c, rid)


@app.get("/api/compare")
def verify(
    left: int,
    right: int,
    left_revision: int | None = None,
    right_revision: int | None = None,
):
    if left == right:
        raise HTTPException(400, "Select two different records")
    with db() as c:
        c.execute("BEGIN")
        a, b = get(c, left), get(c, right)
        if left_revision not in (None, a["revision"]) or right_revision not in (
            None,
            b["revision"],
        ):
            raise HTTPException(409, "Values changed. Reopen both records.")
        return compare(a["data"], b["data"])


@app.get("/api/reconcile")
def reconcile(left: str, right: str):
    """Match complete files by shared supplier and invoice number without guessing ambiguous pairs."""
    if left == right:
        raise HTTPException(400, "Select two different files")
    with db() as c:
        c.execute("BEGIN")

        def groups(doc):
            if not c.execute(
                "select 1 from documents where id=? and state='complete'", (doc,)
            ).fetchone():
                raise HTTPException(409, "Both files must be complete")
            result = {}
            for index, row in enumerate(
                c.execute(
                    "select id,identity from records where doc=? order by id", (doc,)
                )
            ):
                result.setdefault(row["identity"] or row["id"], []).append(
                    (index + 1, row["id"])
                )
            return result

        a, b = groups(left), groups(right)
        rows = []

        def data(rid):
            return json.loads(
                c.execute("select data from records where id=?", (rid,)).fetchone()[0]
            )

        for key in dict.fromkeys([*a, *b]):
            x, y = a.get(key, []), b.get(key, [])
            if isinstance(key, int):
                status = "missing identity"
            elif len(x) > 1 or len(y) > 1:
                status = "ambiguous"
            elif not x or not y:
                status = "unpaired"
            else:
                checks = compare(data(x[0][1]), data(y[0][1]))
                status = (
                    ", ".join(k + " " + v for k, v in checks.items() if v != "match")
                    or "match"
                )
            rows.append(
                dict(
                    invoice=(
                        " / ".join(json.loads(key)) if isinstance(key, str) else None
                    ),
                    left=[i for i, _ in x],
                    right=[i for i, _ in y],
                    status=status,
                )
            )
        return rows


@app.get("/api/documents/{doc}/original")
def original(doc: str):
    path, name = checked_file(doc)
    with authdb() as c:
        audit(c, actor.get(), "original download", doc)
    return FileResponse(
        path,
        media_type="application/octet-stream",
        filename=name,
    )


app.mount("/", StaticFiles(directory="static", html=True))
