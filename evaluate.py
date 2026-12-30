import os, tempfile, time, platform, statistics
from pathlib import Path

tmp = tempfile.TemporaryDirectory()
os.environ.update(DATA=tmp.name, FOLIO_KEY=os.urandom(24).hex())
from fastapi.testclient import TestClient
from app import app
from worker import process
from fixtures import make, digital, label, folder

client = TestClient(app, headers={"Authorization": "Bearer " + os.environ["FOLIO_KEY"]})


def run(path):
    t = time.perf_counter()
    with path.open("rb") as f:
        response = client.post("/api/documents", files={"files": (path.name, f)})
        assert response.status_code == 202, response.text
    doc = response.json()[0]
    assert process()
    get = lambda i: client.get(f"/api/documents/{doc}?index={i}").json()
    first = get(0)
    return first, get, time.perf_counter() - t


if __name__ == "__main__":
    truth = make()
    lines = [
        "# Local evaluation",
        "",
        f"Python {platform.python_version()} on {platform.machine()}, one worker, warm models. Times include in-process HTTP upload, queue claim, parsing, inference, SQLite writes and first result retrieval.",
        "",
        "| File | State | Exact fields | Seconds |",
        "|---|---|---:|---:|",
    ]
    correct = possible = ok = 0
    times = []
    misses = []
    present = found = 0
    for name, expected in truth.items():
        first, get, elapsed = run(folder / name)
        times.append(elapsed)
        count = 0
        if first["state"] == "complete":
            ok += 1
            for i, answer in enumerate(expected):
                result = get(i).get("record", {}).get("data", {})
                count += sum(result.get(k) == v for k, v in answer.items())
                for k, v in answer.items():
                    if v:
                        present += 1
                        found += int(result.get(k) == v)
                    if result.get(k) != v:
                        misses.append(
                            f"{name} record {i+1} {k} expected {v!r}, obtained {result.get(k)!r}"
                        )
        correct += count
        possible += 9 * len(expected)
        lines.append(
            f"| {name} | {first['state']} | {count}/{len(expected)*9} | {elapsed:.3f} |"
        )
    lines += [
        "",
        f"Exact field accuracy **{correct}/{possible} ({correct/possible:.1%})**. Success **{ok}/{len(times)} ({ok/len(times):.1%})**, failure **{len(times)-ok}/{len(times)} ({1-ok/len(times):.1%})**. Mean {statistics.mean(times):.3f} s, median {statistics.median(times):.3f} s, total {sum(times):.3f} s.",
        "",
        "Nine fields per labeled record, including one exact nested line-item list. A completed document can require review. The intentionally damaged PDF counts toward failure and has no accuracy labels. Most synthetic fixtures share a template and were used for development. These scores do not predict accuracy on unseen suppliers.",
        "",
    ]
    lines.extend(
        [
            f"Present fields only, {found}/{present} ({found/present:.1%}). Missing values and empty lists are excluded from this second metric.",
            "",
        ]
        + misses
        + [""]
    )
    path = Path(tmp.name) / "volume.pdf"
    digital(path, [label(i) for i in range(1000)])
    result, get, t = run(path)
    assert result["count"] == 1000 and get(999)["record"]["data"] == label(999)
    lines.append(
        f"Separate volume check, 1,000 digital single-invoice pages in one PDF, {path.stat().st_size:,} bytes. Completed in **{t:.2f} s** ({1000/t:.1f} pages/s). Verified count and final record. No scanned volume or concurrent load tested."
    )
    Path("Evaluation.md").write_text("\n".join(lines) + "\n")
    print(*lines, sep="\n")
