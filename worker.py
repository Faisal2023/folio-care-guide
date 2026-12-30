import time, uuid, logging, json, hashlib
from pathlib import Path
from intelligence import extract, embed, validate
from pipeline import units
from store import root, db, identity, content, event


def claim():
    with db(True) as c:
        job = c.execute(
            "select * from documents where state='queued' or (state='processing' and heartbeat<unixepoch()-300) order by created limit 1"
        ).fetchone()
        if not job:
            return
        doc = job["id"]
        c.execute("delete from records where doc=?", (doc,))
        if job["attempt"] >= 3:
            c.execute(
                "update documents set state='failed',lease=null,error='Worker timeout' where id=?",
                (doc,),
            )
            event(c, doc, "timeout")
            return
        token = uuid.uuid4().hex
        c.execute(
            "update documents set state='processing',done=0,units=0,heartbeat=unixepoch(),lease=?,attempt=attempt+1 where id=?",
            (token, doc),
        )
        event(c, doc, "processing")
        return doc, token


def process():
    job = claim()
    if not job:
        return False
    doc, token = job

    def update(rows, done, total, final=False):
        Path("/tmp/folio-live").touch()
        with db(True) as c:
            if not c.execute(
                "update documents set heartbeat=unixepoch(),done=?,units=?,state=? where id=? and lease=?",
                (done, total, "complete" if final else "processing", doc, token),
            ).rowcount:
                raise RuntimeError()
            c.executemany(
                "insert into records(doc,source,raw,data,notes,errors,identity,vector) values(?,?,?,?,?,?,?,?)",
                rows,
            )
            if final:
                event(c, doc, "complete", count)

    try:
        rows = []
        count = 0
        size = 0
        last = 0
        readable = False
        with db() as c:
            merge = c.execute("select 1 from combined where doc=?", (doc,)).fetchone()
        pages = []
        path = next(root.glob(doc + ".*"))
        with db() as c:
            expected = c.execute(
                "select digest from documents where id=?", (doc,)
            ).fetchone()[0]
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
                raise ValueError("Integrity error")
        for source, text, scan, done, total in units(path):
            if merge:
                pages.append((text, scan))
                if size + len(text) > 250000:
                    raise ValueError()
                if done < total:
                    size += len(text)
                    if time.monotonic() - last > 1:
                        update([], done, total)
                        last = time.monotonic()
                    continue
                source = f"Pages 1–{total}"
                text = "\n".join(p[0] for p in pages)
                scan = any(p[1] or not p[0] for p in pages)
                size = 0
            size += len(text)
            count += 1
            if len(text) > 250000 or size > 50000000 or count > 10000:
                raise ValueError()
            if text.strip():
                readable = True
            data, notes = extract(text)
            if scan:
                notes.append("Verify OCR against original")
            if not text:
                notes.append("No readable text")
            errors = validate(data) + notes
            vector = embed([content(data, text)])[0].tobytes()
            rows.append(
                (
                    doc,
                    source,
                    text,
                    json.dumps(data),
                    json.dumps(notes),
                    json.dumps(errors),
                    identity(data),
                    vector,
                )
            )
            if time.monotonic() - last > 1 or len(rows) >= 32:
                update(rows, done, total)
                rows = []
                last = time.monotonic()
        if not readable:
            raise ValueError()
        update(rows, total, total, True)
    except Exception as e:
        logging.error("Job %s failed (%s)", doc, type(e).__name__)
        with db(True) as c:
            if c.execute(
                "update documents set state='failed',error='Could not read file. Check format, content, encryption and limits.' where id=? and lease=?",
                (doc, token),
            ).rowcount:
                c.execute("delete from records where doc=?", (doc,))
                event(c, doc, "failed", type(e).__name__)
    return True


if __name__ == "__main__":
    while True:
        Path("/tmp/folio-live").touch()
        if not process():
            time.sleep(0.6)
