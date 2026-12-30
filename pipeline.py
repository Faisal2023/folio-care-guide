from concurrent.futures import ThreadPoolExecutor
from collections import deque
import os
import csv, io, subprocess, zipfile
from datetime import datetime
from pathlib import Path
import pymupdf as pdf, openpyxl, xlrd
from PIL import Image, ImageOps, ImageFilter
from intelligence import labels

Image.MAX_IMAGE_PIXELS = 32000000
extensions = {"pdf", "jpg", "jpeg", "png", "tif", "tiff", "xlsx", "xls", "csv"}


def ocr(image):
    if image.width * image.height > 32000000:
        raise ValueError("Image too large")
    gray = ImageOps.autocontrast(ImageOps.exif_transpose(image).convert("L"))
    gray.thumbnail((4000, 4000))
    if gray.width < 1400:
        gray = gray.resize((gray.width * 2, gray.height * 2), Image.Resampling.LANCZOS)
    stream = io.BytesIO()
    gray.filter(ImageFilter.SHARPEN).save(stream, "PNG")
    return (
        subprocess.run(
            ["tesseract", "stdin", "stdout", "-l", "eng", "--psm", "6"],
            input=stream.getvalue(),
            capture_output=True,
            timeout=90,
            check=True,
        )
        .stdout.decode()
        .strip()
    )


def cell(v):
    if v is None:
        return ""
    if isinstance(v, datetime):
        return v.date().isoformat()
    return str(v).replace("\n", " ").replace("\t", " ").strip()


def sheet(rows, title):
    table = []
    for i, row in enumerate(rows):
        if i >= 50000 or len(row) > 256:
            raise ValueError("Sheet exceeds limits")
        cells = list(map(cell, row))
        while cells and not cells[-1]:
            cells.pop()
        if any(cells):
            table.append(cells)
    if not table:
        return
    columns = [labels.get(s.lower().replace("_", " ")) for s in table[0]]
    if "invoice_number" in columns and len(set(columns) - {None}) >= 2:
        groups = {}
        for i, row in enumerate(table[1:], 2):
            pairs = list(zip(columns, row))
            key = dict(pairs).get("invoice_number") or ("row", i)
            group = groups.setdefault(key, [])
            group.extend(
                k + ": " + v
                for k, v in pairs
                if k
                and v
                and k not in ("description", "quantity", "unit_price", "amount")
            )
            if "description" in columns:
                group.append(
                    "Item: "
                    + " | ".join(
                        dict(pairs).get(k, "")
                        for k in ("description", "quantity", "unit_price", "amount")
                    )
                )
            group.extend(
                f"{h}: {v}" for h, k, v in zip(table[0], columns, row) if not k
            )
        for i, lines in enumerate(groups.values(), 1):
            yield f"{title} · group {i}", "\n".join(lines)
    else:
        yield title, "\n".join("\t".join(r) for r in table)


def units(path):
    ext = Path(path).suffix[1:].lower()
    if ext == "pdf":
        with pdf.open(path) as doc:
            if not doc.is_pdf or doc.needs_pass or len(doc) > 3000:
                raise ValueError("Invalid, encrypted or large PDF")
            # Only the main thread touches MuPDF. Bound outstanding raster memory.
            n = max(1, min(4, int(os.getenv("OCR_THREADS", "3"))))
            pending = deque()

            def finish():
                i, text, task = pending.popleft()
                return (
                    f"Page {i}",
                    (task.result() or text) if task else text,
                    bool(task),
                    i,
                    len(doc),
                )

            with ThreadPoolExecutor(max_workers=n) as pool:
                for i, page in enumerate(doc, 1):
                    text = page.get_text(sort=True).strip()
                    task = None
                    if sum(c.isalnum() for c in text) < 16:
                        scale = min(3, 3500 / max(page.rect.width, page.rect.height))
                        pix = page.get_pixmap(
                            matrix=pdf.Matrix(scale, scale), colorspace=pdf.csGRAY
                        )
                        task = pool.submit(
                            ocr,
                            Image.frombytes("L", (pix.width, pix.height), pix.samples),
                        )
                    pending.append((i, text, task))
                    if len(pending) >= n:
                        yield finish()
                while pending:
                    yield finish()
    elif ext in ("png", "jpg", "jpeg", "tif", "tiff"):
        with Image.open(path) as im:
            if (
                im.format not in ("PNG", "JPEG", "TIFF")
                or getattr(im, "n_frames", 1) > 3000
            ):
                raise ValueError()
            for i in range(getattr(im, "n_frames", 1)):
                im.seek(i)
                yield f"Frame {i+1}", ocr(im), True, i + 1, getattr(im, "n_frames", 1)
    else:

        def emit(rows, title, i, n):
            for name, text in sheet(rows, title):
                yield name, text, False, i, n

        if ext == "csv":
            with open(path, encoding="utf-8-sig", newline="") as f:
                sample = f.read(8192)
                f.seek(0)
                if "\0" in sample:
                    raise ValueError()
                try:
                    dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
                except csv.Error:
                    dialect = "excel"
                yield from emit(csv.reader(f, dialect, strict=True), "CSV", 1, 1)
        elif ext == "xlsx":
            with zipfile.ZipFile(path) as z:
                if (
                    sum(a.file_size for a in z.infolist()) > 128 * 1024**2
                    or len(z.filelist) > 5000
                ):
                    raise ValueError()
            book = openpyxl.load_workbook(
                path, read_only=True, data_only=True, keep_links=False
            )
            try:
                for i, s in enumerate(book, 1):
                    if (s.max_column or 0) > 256 or (s.max_row or 0) > 50000:
                        raise ValueError()
                    yield from emit(s.values, s.title, i, len(book.sheetnames))
            finally:
                book.close()
        elif ext == "xls":
            with xlrd.open_workbook(str(path), on_demand=True) as book:
                for i, s in enumerate(book.sheets(), 1):
                    rows = (
                        [
                            (
                                xlrd.xldate_as_datetime(c.value, book.datemode)
                                if c.ctype == xlrd.XL_CELL_DATE
                                else c.value
                            )
                            for c in s.row(j)
                        ]
                        for j in range(s.nrows)
                    )
                    yield from emit(rows, s.name, i, book.nsheets)
