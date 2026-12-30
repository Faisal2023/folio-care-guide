import pytest
from evaluate import client, run, folder, process, make
from intelligence import extract, validate, compare, number
from fixtures import label, digital
from store import db
from worker import claim
from pipeline import units


@pytest.fixture(scope="session")
def truth():
    return make()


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
        client.get("/api/documents", headers={"authorization": "no"}).status_code == 401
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
