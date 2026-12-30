"""Generate a real image-only PDF and exercise model + OCR on every page."""

import io, os, json, time, tempfile, hashlib, uuid
from pathlib import Path
from fixtures import label, raster, pymupdf


def generate(path):
    with pymupdf.open() as pdf:
        for i in range(1000):
            image = raster(label(i)).convert("L")
            buf = io.BytesIO()
            image.save(buf, format="JPEG", quality=80)
            page = pdf.new_page(width=480, height=360)
            page.insert_image(page.rect, stream=buf.getvalue())
        pdf.save(path)
    with pymupdf.open(path) as pdf:
        assert len(pdf) == 1000 and all(
            not p.get_text().strip() and p.get_images() for p in pdf
        )


def main():
    with tempfile.TemporaryDirectory() as tmp:
        os.environ.update(
            DATA=tmp, OMP_THREAD_LIMIT="1", TOKENIZERS_PARALLELISM="false"
        )
        from worker import process
        from store import root, db

        doc = uuid.uuid4().hex
        path = root / (doc + ".pdf")
        generate(path)
        size = path.stat().st_size
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        print("Starting OCR", size, flush=True)
        with db(True) as c:
            c.execute(
                "insert into documents(id,name,size,digest) values(?,?,?,?)",
                (doc, "scanned.pdf", size, digest),
            )
        start = time.perf_counter()
        assert process()
        elapsed = time.perf_counter() - start
        with db() as c:
            job = c.execute("select * from documents").fetchone()
            rows = c.execute("select data,notes from records order by id").fetchall()
        assert (
            job["state"] == "complete"
            and len(rows) == 1000
            and all("Verify OCR" in r["notes"] for r in rows)
        )
        fields = {k: 0 for k in label(0)}
        exact = 0
        for i, r in enumerate(rows):
            d = json.loads(r["data"])
            exact += int(d == label(i))
            for k, v in label(i).items():
                fields[k] += int(d.get(k) == v)
        report = dict(
            bytes=size,
            pages=len(rows),
            worker_seconds=elapsed,
            ocr_threads=int(os.getenv("OCR_THREADS", "3")),
            exact_records=exact,
            correct=fields,
            pages_per_second=1000 / elapsed,
        )
        print(report)
        Path("scan-results.json").write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
