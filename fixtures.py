from PIL import Image, ImageDraw, ImageFont, ImageFilter
import pymupdf, openpyxl, xlwt, csv, json
from pathlib import Path

folder = Path("samples")


def label(i):
    return dict(
        invoice_number=f"INV-{4200+i}",
        invoice_date="2026-03-12",
        supplier_name="Northwind Paper",
        customer_name="Harbor Studio",
        subtotal="120.00",
        tax="12.00",
        total="132.00",
        currency="USD",
        line_items=[
            dict(description="Paper", quantity="3", unit_price="40.00", amount="120.00")
        ],
    )


def lines(d):
    return [k.replace("_", " ").title() + ": " + v for k, v in list(d.items())[:8]] + [
        "Item: Paper | 3 | 40.00 | 120.00"
    ]


def raster(d):
    im = Image.new("RGB", (1200, 900), "white")
    draw = ImageDraw.Draw(im)
    for i, s in enumerate(lines(d)):
        draw.text(
            (60, 40 + 85 * i), s, "black", font=ImageFont.truetype("DejaVuSans.ttf", 42)
        )
    return im


def digital(path, labels):
    with pymupdf.open() as doc:
        for d in labels:
            page = doc.new_page()
            page.insert_text((55, 80), "\n".join(lines(d)), fontsize=16, lineheight=1.8)
        doc.save(path, deflate=True)


def make():
    folder.mkdir(exist_ok=True)
    truth = {}
    for i, name in enumerate(
        [
            "Northwind.pdf",
            "Delivery.png",
            "Receipt.jpg",
            "Archive.tiff",
            "Scan.pdf",
            "Orders.csv",
            "Ledger.xlsx",
            "Legacy.xls",
        ]
    ):
        d = label(i)
        truth[name] = [d]
        path = folder / name
        rows = [
            list(d)[:-1] + list(d["line_items"][0]),
            list(d.values())[:-1] + list(d["line_items"][0].values()),
        ]
        if i == 0:
            digital(path, [d])
        if i == 1:
            raster(d).filter(ImageFilter.GaussianBlur(1.4)).save(path)
        if i == 2:
            raster(d).resize((800, 600)).save(path, quality=60)
        if i == 3:
            truth[name].append(label(12))
            raster(d).save(
                path,
                save_all=True,
                append_images=[raster(label(12))],
                compression="tiff_deflate",
            )
        if i == 4:
            raster(d).save(path, "PDF", resolution=150)
        if i == 5:
            with path.open("w", newline="") as f:
                csv.writer(f).writerows(rows)
        if i == 6:
            wb = openpyxl.Workbook()
            ws = wb.active
            ws.title = "March"
            for row in rows:
                ws.append(row)
            extra = label(0)
            extra["total"] = "135.00"
            truth[name].append(extra)
            ws = wb.create_sheet("April")
            ws.append(rows[0])
            ws.append(list(extra.values())[:-1] + rows[1][-4:])
            wb.save(path)
        if i == 7:
            wb = xlwt.Workbook()
            ws = wb.add_sheet("Orders")
            for j, row in enumerate(rows):
                for k, v in enumerate(row):
                    ws.write(j, k, v)
            wb.save(str(path))
    with pymupdf.open() as doc:
        p = doc.new_page()
        p.insert_text(
            (44, 50),
            "RECEIPT\nInvoice reference: TX-87\nDate issued: 2026-01-02\nVendor company: Glen Coffee\nSold to: Bright Co\nNet value: 25.00\nVAT amount: 2.50\nAmount due: EUR 27.50\nCoffee 2 10.00 20.00\nTea 1 5.00 5.00",
            fontsize=14,
        )
        doc.save(folder / "Cafe.pdf")
    truth["Cafe.pdf"] = [
        dict(
            invoice_number="TX-87",
            invoice_date="2026-01-02",
            supplier_name="Glen Coffee",
            customer_name="Bright Co",
            subtotal="25.00",
            tax="2.50",
            total="27.50",
            currency="EUR",
            line_items=[
                dict(
                    description="Coffee",
                    quantity="2",
                    unit_price="10.00",
                    amount="20.00",
                ),
                dict(description="Tea", quantity="1", unit_price="5.00", amount="5.00"),
            ],
        )
    ]
    (folder / "Partial.csv").write_text(
        "Supplier,Oak Studio\nInvoice Number,PO-203\nTotal,18.00\n"
    )
    truth["Partial.csv"] = [
        dict(
            invoice_number="PO-203",
            invoice_date=None,
            supplier_name="Oak Studio",
            customer_name=None,
            subtotal=None,
            tax=None,
            total="18.00",
            currency=None,
            line_items=[],
        )
    ]
    (folder / "Damaged.pdf").write_bytes(b"%PDF-1.7 truncated")
    truth["Damaged.pdf"] = []
    (folder / "labels.json").write_text(json.dumps(truth, indent=2))
    return truth


if __name__ == "__main__":
    make()
