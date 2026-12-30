"""Run only against a dedicated test deployment. Every run creates 48 records/files."""

import os, time, math, json, ssl, threading, statistics
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import httpx

origin = os.environ["FOLIO_ORIGIN"]
ca = ssl.create_default_context(cafile=os.environ.get("BENCH_CA"))
names = [
    "Orders.csv",
    "Northwind.pdf",
    "Receipt.jpg",
    "Scan.pdf",
    "Ledger.xlsx",
    "Legacy.xls",
]
clients = 8
barrier = threading.Barrier(clients, timeout=60)
clock = time.perf_counter


def exercise(i):
    requests = []
    jobs = []
    with httpx.Client(
        base_url=origin + "/api/",
        headers={"X-Folio-Request": "1", "Origin": origin},
        verify=ca,
        trust_env=False,
        timeout=60,
    ) as c:

        def call(category, method, url, **options):
            t = clock()
            res = c.request(method, url, **options)
            requests.append((category, res.status_code, clock() - t))
            res.raise_for_status()
            return res.json()

        # Stage login separately to respect the bounded scrypt worker pool.
        time.sleep(i * 0.55)
        call(
            "login",
            "POST",
            "login",
            json=dict(username=f"bench{i:02d}", password=os.environ["BENCH_PASSWORD"]),
        )
        barrier.wait()
        begin = clock()
        for seq in range(len(names)):
            name = names[(i + seq) % len(names)]
            start = clock()
            doc = call(
                "upload",
                "POST",
                "documents",
                files={"files": (name, Path("samples", name).read_bytes())},
            )[0]
            while True:
                time.sleep(0.6)
                result = call("status", "GET", "documents/" + doc)
                if result["state"] in ("failed", "complete"):
                    break
                if clock() - start > 180:
                    raise TimeoutError(doc)
            jobs.append((name, result["state"], clock() - start))
            mode = "semantic" if seq % 2 else "keyword"
            res = call(
                mode,
                "GET",
                "documents",
                params={
                    "q": "paper supplier" if seq % 2 else name,
                    "semantic": bool(seq % 2),
                },
            )
            assert res["total"] > 0
        end = clock()
        call("logout", "POST", "logout")
        return begin, end, requests, jobs


def metrics(times):
    return dict(
        n=len(times),
        median_s=statistics.median(times),
        p95_s=sorted(times)[math.ceil(0.95 * len(times)) - 1],
        max_s=max(times),
    )


if __name__ == "__main__":
    with ThreadPoolExecutor(max_workers=clients) as pool:
        r = list(pool.map(exercise, range(clients)))
    duration = max(row[1] for row in r) - min(row[0] for row in r)
    jobs = [j for row in r for j in row[3]]
    requests = [q for row in r for q in row[2]]
    report = dict(
        clients=clients,
        elapsed_s=duration,
        files=len(jobs),
        complete=sum(j[1] == "complete" for j in jobs),
        files_per_second=len(jobs) / duration,
        requests=len(requests),
        http_errors=sum(s >= 400 for _, s, _ in requests),
        end_to_end=metrics([j[2] for j in jobs]),
        latency={
            cat: metrics([t for k, s, t in requests if k == cat])
            for cat in sorted(set(q[0] for q in requests))
        },
        jobs=jobs,
    )
    Path("load-results.json").write_text(json.dumps(report, indent=2) + "\n")
    print({k: v for k, v in report.items() if k != "jobs"})
