from functools import lru_cache
from datetime import date
from decimal import Decimal
import re, numpy as np, onnxruntime as ort
from tokenizers import Tokenizer
from pydantic import BaseModel, ConfigDict, Field


class Item(BaseModel):
    model_config = ConfigDict(extra="forbid", str_max_length=500)
    description: str | None = None
    quantity: str | None = None
    unit_price: str | None = None
    amount: str | None = None


class Invoice(BaseModel):
    model_config = ConfigDict(extra="forbid", str_max_length=500)
    invoice_number: str | None = None
    invoice_date: str | None = None
    supplier_name: str | None = None
    customer_name: str | None = None
    subtotal: str | None = None
    tax: str | None = None
    total: str | None = None
    currency: str | None = None
    line_items: list[Item] = Field(default_factory=list, max_length=5000)


aliases = {
    "invoice_number": "invoice number|invoice no|invoice id|invoice #|receipt number|receipt no|inv no",
    "invoice_date": "invoice date|date|issue date|date issued|receipt date",
    "supplier_name": "supplier|supplier name|from|vendor|seller|merchant|vendor name",
    "customer_name": "customer|customer name|bill to|buyer|client|billed to",
    "subtotal": "subtotal|sub total|net amount",
    "tax": "tax|vat|gst|sales tax|tax amount",
    "total": "total|grand total|amount due|total amount|balance due|invoice total",
    "currency": "currency|currency code",
    "description": "item|description|product|service",
    "quantity": "quantity|qty",
    "unit_price": "unit price|price|rate",
    "amount": "amount|line total",
}
labels = {a: k for k, v in aliases.items() for a in v.split("|")}
fields = list(aliases)[:8]
options = ort.SessionOptions()
options.intra_op_num_threads = 1
session = ort.InferenceSession(
    "model/model_quantized.onnx", options, providers=["CPUExecutionProvider"]
)
tokenizer = Tokenizer.from_file("model/tokenizer.json")
tokenizer.enable_truncation(max_length=256)
tokenizer.enable_padding()


def embed(texts):
    rows = tokenizer.encode_batch(texts)
    inputs = {
        name: np.array([getattr(r, key) for r in rows], dtype=np.int64)
        for name, key in [
            ("input_ids", "ids"),
            ("attention_mask", "attention_mask"),
            ("token_type_ids", "type_ids"),
        ]
    }
    out = session.run(None, inputs)[0]
    vectors = (out * inputs["attention_mask"][:, :, None]).sum(1)
    return (
        vectors / np.maximum(np.linalg.norm(vectors, axis=1, keepdims=True), 1e-9)
    ).astype("float32")


prototypes = embed(list(labels))


@lru_cache(2048)
def classify(label):
    label = label.lower().strip(" .:").replace("_", " ")
    if label in labels:
        return labels[label], False
    if not re.fullmatch("[a-z ]{3,35}", label):
        return None, False
    scores = prototypes @ embed([label])[0]
    best = int(scores.argmax())
    return (list(labels.values())[best], True) if scores[best] > 0.76 else (None, False)


def number(s):
    if not s:
        return None
    s = re.sub(r"^(?:[A-Z]{3}\s+|[$€£])", "", s.strip())
    if re.fullmatch(r"-?(?:\d{1,16}|\d{1,3}(?:,\d{3}){1,4})(?:\.\d{1,6})?", s):
        return Decimal(s.replace(",", ""))
    return None


def validate(d):
    errors = []
    for k in fields + ["line_items"]:
        if not d.get(k) or isinstance(d[k], str) and not d[k].strip():
            errors.append("Missing " + k)
    if d.get("invoice_date"):
        try:
            date.fromisoformat(d["invoice_date"])
        except ValueError:
            errors.append("Expected ISO date YYYY-MM-DD")
    for key in ("total", "subtotal", "tax"):
        val = d.get(key) or ""
        if val.startswith(("€", "$", "£")):
            errors.append("Verify currency symbol in " + key)
    if d.get("currency") and not re.fullmatch("[A-Z]{3}", d["currency"]):
        errors.append("Invalid currency format")

    def check(o, k, prefix=""):
        v = number(o.get(k))
        if v is None or v < 0 or k == "quantity" and not v:
            errors.append(prefix + "Invalid " + k)
        return v

    sub, tax, total = [check(d, k) if d.get(k) else None for k in fields[4:7]]
    if None not in (sub, tax, total) and sub + tax != total:
        errors.append("Subtotal + tax differs from total")
    amounts = []
    for i, item in enumerate(d["line_items"], 1):
        prefix = f"Line {i} · "
        if not item.get("description"):
            errors.append(prefix + "Missing description")
        q, p, a = [check(item, k, prefix) for k in ("quantity", "unit_price", "amount")]
        if None not in (q, p, a) and q * p != a:
            errors.append(prefix + "Quantity × price differs from amount")
        amounts.append(a)
    if amounts and sub is not None and None not in amounts and sum(amounts) != sub:
        errors.append("Line amounts differ from subtotal")
    return errors


def extract(text):
    values = {}
    notes = set()
    items = []
    header = None

    def put(k, v, uncertain=False):
        if k not in fields or not v:
            return
        if len(v) > 500:
            notes.add("Oversized value for " + k)
            return
        if uncertain:
            notes.add("Check inferred label for " + k)
        if k in values and values[k] != v:
            notes.add("Conflicting " + k)
            values[k] = None
        else:
            values[k] = v

    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if len(line) > 2000:
            notes.add("Long source line requires review")
            continue
        parts = [x.strip() for x in raw.split("\t")]
        if len(parts) >= 4:
            keys = [labels.get(x.lower().replace("_", " ")) for x in parts]
            if "description" in keys and "amount" in keys:
                header = keys
                continue
            if header and parts[0].lower() not in labels:
                row = dict(zip(header, parts))
                items.append({k: row.get(k) or None for k in list(aliases)[8:]})
                continue
        match = re.fullmatch(
            r"(?:item\s*[:|]\s*)?(.+?)\s*[| ]\s*(\d+(?:\.\d+)?)\s*[| ]\s*([\d.,]+)\s*[| ]\s*([\d.,]+)",
            line,
            re.I,
        )
        if match:
            items.append(dict(zip(list(aliases)[8:], match.groups())))
            continue
        pair = re.split(r"\s*[:\t]\s*", line, maxsplit=1)
        if len(pair) == 2:
            k, guess = classify(pair[0])
            put(k, pair[1].strip(), guess)
        else:
            for a in sorted(labels, key=len, reverse=True):
                m = re.fullmatch(re.escape(a) + r"\.?\s+(.+)", line, re.I)
                if m:
                    put(labels[a], m[1])
                    break
    for k in fields[4:7]:
        if values.get(k):
            m = re.fullmatch(r"([A-Z]{3})\s+([\d.,]+)", values[k])
            if m:
                put("currency", m[1])
                values[k] = m[2]
    return Invoice(**values, line_items=items).model_dump(), sorted(notes)


def compare(a, b):
    def norm(k, v):
        if isinstance(v, list):
            return [norm("", x) for x in v]
        if isinstance(v, dict):
            return {key: norm(key, val) for key, val in v.items()}
        if (
            k in ("subtotal", "tax", "total", "quantity", "amount", "unit_price")
            and number(v) is not None
        ):
            return number(v)
        return " ".join(v.casefold().split()) if v else None

    return {
        k: (
            "missing"
            if not a[k] or not b[k]
            else "match" if norm(k, a[k]) == norm(k, b[k]) else "different"
        )
        for k in a
    }
