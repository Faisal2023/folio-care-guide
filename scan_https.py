"""Repeat the 1,000-page test via TLS and malware scanning on a QA deployment."""

import os, time, ssl, tempfile, json
from pathlib import Path
import httpx
from scan_benchmark import generate, label


def main():
    origin = os.environ["FOLIO_ORIGIN"]
    with tempfile.TemporaryDirectory() as tmp, httpx.Client(
        base_url=origin + "/api/",
        headers={"X-Folio-Request": "1", "Origin": origin},
        verify=ssl.create_default_context(cafile=os.getenv("BENCH_CA")),
        trust_env=False,
        timeout=450,
    ) as c:
        pdf = Path(tmp) / "scanned.pdf"
        if os.getenv("SCAN_FIXTURE"):
            pdf = Path(os.environ["SCAN_FIXTURE"])
        else:
            generate(pdf)
        c.post(
            "login",
            json={"username": "bench00", "password": os.environ["BENCH_PASSWORD"]},
        ).raise_for_status()
        start = time.perf_counter()
        with pdf.open("rb") as f:
            result = c.post("documents", files={"files": (pdf.name, f)})
            result.raise_for_status()
            doc = result.json()[0]
        accepted = time.perf_counter() - start
        print("Accepted after", accepted, flush=True)

        def fetch(i):
            return (
                c.get(f"documents/{doc}", params={"index": i}).raise_for_status().json()
            )

        milestone = 0
        while True:
            r = fetch(0)
            if r["state"] == "failed" or time.perf_counter() - start > 3600:
                raise RuntimeError(r["error"])
            if r["done"] >= milestone:
                print("Progress", r["done"], flush=True)
                milestone += 100
            if r["state"] == "complete":
                break
            time.sleep(2)
        elapsed = time.perf_counter() - start
        assert r["count"] == r["units"] == 1000 and r["issues"] == 1000
        checks = [0, 249, 499, 749, 999]
        for i in checks:
            rec = fetch(i)["record"]
            assert (
                rec["data"] == label(i)
                and "Verify OCR against original" in rec["notes"]
            )
        c.post("logout").raise_for_status()
        report = dict(
            bytes=pdf.stat().st_size,
            pages=r["count"],
            flagged=r["issues"],
            accepted_s=accepted,
            wall_s=elapsed,
            verified_pages=[i + 1 for i in checks],
        )
        print(report)
        Path("scan-https.json").write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
