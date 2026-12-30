import json
import pytest
from fastapi.testclient import TestClient
from evaluate import client, run, folder, process
from intelligence import extract, validate, compare, number
from fixtures import label, digital
from store import db
from worker import claim
from pipeline import units


@pytest.fixture(scope="session")
def truth():
    return json.loads((folder / "labels.json").read_text())


@pytest.mark.parametrize(
    "name",
    [
        "Northwind.pdf",
        "Delivery.png",
        "Receipt.jpg",
        "Scan.pdf",
        "Archive.tiff",
        "Ledger.xlsx",
        "Legacy.xls",
        "Orders.csv",
        "Partial.csv",
    ],
)
def test_pipeline(name, truth):
    d, get, _ = run(folder / name)
    assert d["count"] == len(truth[name])
    assert (
        client.get("/api/documents/" + d["id"] + "/original").content
        == (folder / name).read_bytes()
    )
    for i, data in enumerate(truth[name]):
        r = get(i)["record"]
        assert r["data"] == data
        if name.endswith(("jpg", "png", "tiff")) or name == "Scan.pdf":
            assert "Verify OCR against original" in r["errors"]


def test_model_and_missing():
    d, notes = extract(
        "Vendor company: Glen Coffee\nInvoice reference: INV-7\nTotal: 23.44\nTotal: 12.55"
    )
    assert d["supplier_name"] == "Glen Coffee" and d["invoice_number"] == "INV-7"
    assert "Check inferred label for supplier_name" in notes
    assert d["total"] is None and d["tax"] is None
    assert "Missing total" in validate(d)


def test_money():
    d = label(1)
    assert not validate(d)
    d["tax"] = "-1"
    d["line_items"][0]["amount"] = "105.99"
    errors = validate(d)
    assert len(errors) == 4
    assert number("1,250.21") and number("1,02") is None
    d["invoice_date"] = "2026-02-30"
    assert any("date" in m for m in validate(d))


def test_upload_retry(truth):
    assert (
        TestClient(client.app)
        .get("/api/documents", headers={"authorization": "Bearer obsolete"})
        .status_code
        == 401
    )
    assert (
        client.post("/api/documents", files={"files": ("x.exe", b"xx")}).status_code
        == 400
    )
    j = client.post(
        "/api/documents",
        files=[
            ("files", (n, (folder / n).read_bytes()))
            for n in ("Damaged.pdf", "Orders.csv")
        ],
    ).json()
    assert process() and process()
    url = "/api/documents/" + j[0]
    assert client.get(url).json()["state"] == "failed"
    assert client.post(url + "/retry").status_code == 202
    assert client.post(url + "/retry").status_code == 409
    assert process() and client.get(url).json()["state"] == "failed"


def test_verification_and_correction(truth, tmp_path):
    f = tmp_path / "original.pdf"
    digital(f, [label(0)])
    r = run(f)[0]["record"]
    s = run(folder / "Ledger.xlsx")[1](1)["record"]
    rows = client.get(f"/api/reconcile?left={r['doc']}&right={s['doc']}").json()
    assert [row["status"] for row in rows] == ["total different", "unpaired"]
    assert s["duplicate"] and "Subtotal + tax differs from total" in s["errors"]
    path = f"/api/compare?left={r['id']}&right={s['id']}"
    assert client.get(path).json()["total"] == "different"
    r2 = run(f)[0]["record"]
    assert set(
        client.get(f"/api/compare?left={r['id']}&right={r2['id']}").json().values()
    ) == {"match"}
    s["data"]["total"] = "132.0"
    url = "/api/records/" + str(s["id"])
    edit = {k: s[k] for k in ("data", "revision")}
    assert client.put(url, json=edit).json()["revision"] == 2
    assert client.put(url, json=edit).status_code == 409
    assert client.get(path).json()["total"] == "match"
    assert client.get("/api/documents?q=135.00").json()["items"][0]["index"] == 1
    assert (
        client.get("/api/documents?q=paper%20supplier&semantic=true").json()["total"]
        > 0
    )


def test_recovery(truth):
    doc = client.post(
        "/api/documents",
        files={"files": ("a.csv", (folder / "Orders.csv").read_bytes())},
    ).json()[0]
    assert claim()[0] == doc and claim() is None
    with db(True) as c:
        c.execute("update documents set heartbeat=0 where id=?", (doc,))
    assert process()
    assert client.get("/api/documents/" + doc).json()["state"] == "complete"


def test_grouped_rows(tmp_path):
    f = tmp_path / "data.csv"
    f.write_text(
        "Invoice Number,Supplier,Description,Qty,Price,Amount\nA,Oak,Pen,2,3,6\nA,Oak,Book,1,2,2\nB,Maple,Paper,3,1,3\n"
    )
    rows = list(units(f))
    assert len(rows) == 2 and len(extract(rows[0][1])[0]["line_items"]) == 2


def test_combine(tmp_path):
    import pymupdf

    with pymupdf.open() as pdf:
        pdf.new_page().insert_text((50, 50), "Invoice number: L-100\nSupplier: Oak")
        pdf.new_page().insert_text((50, 50), "Tax: 5\nTotal: 55\nSubtotal: 50")
        doc = client.post(
            "/api/documents?combine=true", files={"files": ("two.pdf", pdf.tobytes())}
        ).json()[0]
    assert process()
    result = client.get("/api/documents/" + doc).json()
    assert result["count"] == 1 and result["units"] == 2
    assert (
        result["record"]["data"]["invoice_number"] == "L-100"
        and result["record"]["data"]["total"] == "55"
    )


def signed_in(name, role):
    import secrets
    from accounts import put

    p = secrets.token_hex(20)
    put(name, p, role)
    c = TestClient(client.app, headers={"X-Folio-Request": "1"})
    response = c.post("/api/login", json={"username": name, "password": p})
    assert (
        response.status_code == 200
        and "HttpOnly" in response.headers["set-cookie"]
        and "samesite=strict" in response.headers["set-cookie"].lower()
    )
    return c, p


def test_per_user_session_and_logout():
    from accounts import authdb

    c, p = signed_in("alice", "reviewer")
    assert c.get("/api/me").json()["name"] == "alice"
    token = c.cookies.get("folio_local")
    with authdb() as conn:
        row = conn.execute("select verifier from users where name='alice'").fetchone()
        assert p.encode() not in row[0]
        assert not conn.execute(
            "select * from sessions where token=?", (token,)
        ).fetchone()
    assert c.post("/api/logout").status_code == 200
    c.cookies.set("folio_local", token)
    assert c.get("/api/me").status_code == 401


def test_origin_and_privileges():
    c, _ = signed_in("readonly", "viewer")
    assert c.get("/api/documents").status_code == 200
    for path in ("/api/documents", "/api/documents/x/retry"):
        assert c.post(path).status_code == 403
    assert c.put("/api/records/1", json={}).status_code == 403
    assert c.get("/api/documents/abc/original").status_code == 403
    assert c.get("/api/audit").status_code == 403
    assert (
        client.post(
            "/api/logout", headers={"Origin": "https://unrelated.invalid"}
        ).status_code
        == 403
    )
    assert (
        client.get("/api/me", headers={"Host": "unrelated.invalid"}).status_code == 400
    )
    assert TestClient(client.app).post("/api/login", json={}).status_code == 403


def test_password_rotation_and_disable():
    from accounts import put, disable, authdb

    c, p = signed_in("rotate", "reviewer")
    put("rotate", p + "new", "viewer")
    assert c.get("/api/me").status_code == 401
    assert (
        c.post("/api/login", json={"username": "rotate", "password": p}).status_code
        == 401
    )
    assert (
        c.post(
            "/api/login", json={"username": "rotate", "password": p + "new"}
        ).status_code
        == 200
    )
    disable("rotate")
    assert c.get("/api/me").status_code == 401


@pytest.mark.parametrize("column,age", [("created", 28801), ("last_seen", 1801)])
def test_expiry(column, age):
    from accounts import authdb

    c, _ = signed_in("expiry", "viewer")
    with authdb() as conn:
        conn.execute(
            f"update sessions set {column}=unixepoch()-? where name='expiry'", (age,)
        )
    assert c.get("/api/me").status_code == 401


def test_audit_and_quota():
    from accounts import permit

    c, _ = signed_in("auditor", "admin")
    doc = c.post(
        "/api/documents", files={"files": ("sample.csv", b"Name,Value\nItem,2")}
    ).json()[0]
    assert process()
    assert c.get("/api/documents/" + doc + "/original").status_code == 200
    records = c.get("/api/audit").json()
    assert any(
        r["actor"] == "auditor" and r["doc"] == doc for r in records["documents"]
    )
    assert any(
        r["actor"] == "auditor" and r["action"] == "original download"
        for r in records["security"]
    )
    assert permit("sample", 2) and permit("sample", 2) and not permit("sample", 2)
    assert (
        c.post(
            "/api/documents", files={"files": ("wrong.pdf", b"not a pdf")}
        ).status_code
        == 400
    )


def test_scan_outage_rejects_batch(monkeypatch):
    import security

    def offline():
        raise OSError()

    monkeypatch.setattr(security, "scanner", "offline")
    monkeypatch.setattr(security, "scanner_version", offline)
    before = client.get("/api/documents").json()["total"]
    assert (
        client.post("/api/documents", files={"files": ("test.csv", b"A,B")}).status_code
        == 503
    )
    assert client.get("/api/documents").json()["total"] == before


def test_login_throttling():
    c = TestClient(client.app, headers={"X-Folio-Request": "1"})
    for i in range(9):
        r = c.post("/api/login", json={"username": "noaccount", "password": "bad"})
        assert r.status_code == (401 if i < 8 else 429)


def test_admin_operations():
    c, _ = signed_in("operator", "admin")
    assert client.get("/api/operations").status_code == 403
    assert c.get("/api/operations").json()["free_bytes"] > 0


def test_stale_signature_block(monkeypatch):
    import security

    class Stub:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def sendall(self, arg):
            pass

        def recv(self, n):
            return b"ClamAV 1.5/1234/Tue Jan  1 00:00:00 2019\0"

    monkeypatch.setattr(security, "scanner", "stub")
    monkeypatch.setattr(security.socket, "create_connection", lambda *a, **k: Stub())
    with pytest.raises(ValueError):
        security.scanner_version()


def test_file_integrity():
    from store import root

    doc = client.post(
        "/api/documents", files={"files": ("invoice.csv", b"Total,500")}
    ).json()[0]
    try:
        (root / (doc + ".csv")).write_bytes(b"Total,15")
        assert process()
        assert client.get("/api/documents/" + doc).json()["state"] == "failed"
        assert client.get("/api/documents/" + doc + "/original").status_code == 409
        assert client.post("/api/documents/" + doc + "/retry").status_code == 409
    finally:
        (root / (doc + ".csv")).write_bytes(b"Total,500")


def test_offline_restore_and_retention():
    from maintenance import check, expire
    from accounts import directory
    from store import root

    check(root, directory)
    doc = client.post(
        "/api/documents", files={"files": ("sample.csv", b"Invoice,Amount\nX,9")}
    ).json()[0]
    assert process()
    with db(True) as c:
        c.execute(
            "update documents set created=datetime('now','-2 days') where id=?", (doc,)
        )
    expire(1, False)
    assert (root / (doc + ".csv")).exists()
    expire(1, True)
    assert not (root / (doc + ".csv")).exists()
    assert client.get("/api/documents/" + doc).status_code == 404
