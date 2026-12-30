import React, { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import {
  Layers,
  Files,
  CheckCircle2,
  AlertCircle,
  CloudUpload,
  Search,
  ChevronRight,
  ChevronLeft,
  ArrowLeft,
  GitCompare,
  LogOut,
  X,
  LoaderCircle,
  FileText,
  FileSpreadsheet,
  Image as Photo,
  Plus,
  ShieldCheck,
  ArrowRight,
  RefreshCw,
  FolderOpen,
} from "lucide-react";
import "./ui.css";

const statuses = {
  review: "Needs review",
  complete: "Validated",
  active: "In progress",
  failed: "Failed",
  queued: "Queued",
  processing: "Processing",
};
const title = (k) =>
  k.replaceAll("_", " ").replace(/^./, (x) => x.toUpperCase());
async function api(route, method = "GET", body, background = false) {
  const res = await fetch("/api/" + route, {
    method,
    body,
    headers: {
      "X-Folio-Request": "1",
      ...(background ? { "X-Background": "1" } : {}),
      ...(typeof body === "string"
        ? { "Content-Type": "application/json" }
        : {}),
    },
  });
  const value = await res.json();
  if (!res.ok) {
    if (res.status === 401 && route !== "login" && route !== "me")
      location.reload();
    throw Error(
      typeof value.detail === "string" ? value.detail : "Check input values",
    );
  }
  return value;
}
function Mark() {
  return (
    <div className="brand">
      <Layers size={29} strokeWidth={2.5} />
      Folio
    </div>
  );
}
function FileIcon({ name }) {
  const ext = name.toLowerCase().split(".").pop(),
    type =
      ext === "pdf"
        ? "pdf"
        : ["xls", "xlsx", "csv"].includes(ext)
          ? "sheet"
          : "image",
    Icon =
      type === "pdf" ? FileText : type === "sheet" ? FileSpreadsheet : Photo;
  return (
    <span className={"icon " + type}>
      <Icon size={19} />
    </span>
  );
}
function App() {
  const [combine, setCombine] = useState(false);
  const [jump, setJump] = useState(1);
  const [auth, login] = useState(null),
    [error, fail] = useState(""),
    [list, set] = useState({ counts: {}, items: [] }),
    [q, query] = useState(""),
    [semantic, mode] = useState(false),
    [status, filter] = useState(""),
    [offset, page] = useState(0),
    [doc, show] = useState(),
    [pin, hold] = useState(),
    [comparison, compare] = useState(),
    [tick, refresh] = useState(0),
    [busy, uploading] = useState(false),
    [drag, hover] = useState(false);
  useEffect(() => {
    sessionStorage.removeItem("folioKey");
    api("me")
      .then(login)
      .catch(() => login(false));
  }, []);
  const viewer = auth?.role === "viewer";
  function sync() {
    refresh((x) => x + 1);
  }
  function report(e) {
    fail(e.message);
  }
  useEffect(() => {
    if (!auth) return;
    let cancel = false,
      timer;
    let repeated = false;
    async function load() {
      try {
        const r = await api(
          "documents?" + new URLSearchParams({ q, semantic, status, offset }),
          "GET",
          undefined,
          repeated,
        );
        if (!cancel) {
          repeated = true;
          set(r);
          timer = setTimeout(load, r.counts.active ? 1200 : 12000);
        }
      } catch (e) {
        if (!cancel) report(e);
      }
    }
    timer = setTimeout(load, q ? 300 : 0);
    return () => {
      cancel = true;
      clearTimeout(timer);
    };
  }, [auth, q, semantic, status, offset, tick]);
  function home(s = "") {
    filter(s);
    page(0);
    show(null);
    compare(null);
    sync();
  }
  async function open(id, index = 0) {
    try {
      const d = await api("documents/" + id + "?index=" + index);
      setJump(index + 1);
      show({ ...d, index });
      compare(null);
      window.scrollTo(0, 0);
    } catch (e) {
      report(e);
    }
  }
  async function upload(files) {
    if (!files.length) return;
    uploading(true);
    fail("");
    try {
      const data = new FormData();
      for (let f of files) data.append("files", f);
      await api("documents?combine=" + combine, "POST", data);
      query("");
      home();
    } catch (e) {
      report(e);
    } finally {
      uploading(false);
    }
  }
  async function save(e) {
    e.preventDefault();
    try {
      const r = await api(
        "records/" + doc.record.id,
        "PUT",
        JSON.stringify({
          revision: doc.record.revision,
          data: doc.record.data,
        }),
      );
      await open(doc.id, doc.index);
      if (pin?.record.id === r.id) hold(null);
      sync();
    } catch (e) {
      report(e);
    }
  }
  async function download() {
    try {
      const response = await fetch("/api/documents/" + doc.id + "/original", {
        headers: { "X-Folio-Request": "1" },
      });
      if (!response.ok) throw Error("Original unavailable");
      const url = URL.createObjectURL(await response.blob()),
        a = document.createElement("a");
      a.href = url;
      a.download = doc.name;
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 60000);
    } catch (e) {
      report(e);
    }
  }
  async function verify() {
    try {
      compare(
        await api(
          "compare?left=" +
            pin.record.id +
            "&right=" +
            doc.record.id +
            "&left_revision=" +
            pin.record.revision +
            "&right_revision=" +
            doc.record.revision,
        ),
      );
    } catch (e) {
      report(e);
    }
  }
  function edit(k, v) {
    show({
      ...doc,
      dirty: true,
      record: { ...doc.record, data: { ...doc.record.data, [k]: v } },
    });
  }
  const r = doc?.record,
    items = r?.data.line_items;
  const warning = error && (
    <div role="alert">
      {error}
      <button onClick={() => fail("")}>
        <X />
      </button>
    </div>
  );
  if (auth === null) return <main>Opening workspace…</main>;
  if (!auth)
    return (
      <main className="login">
        <form
          className="card"
          onSubmit={async (e) => {
            e.preventDefault();
            try {
              const result = await api(
                "login",
                "POST",
                JSON.stringify({
                  username: e.target.username.value,
                  password: e.target.secret.value,
                }),
              );
              fail("");
              login(result);
            } catch (e) {
              report(e);
            }
          }}
        >
          <Mark />
          <h1>Open workspace</h1>
          <p>Sign in with your individual account.</p>
          <input
            name="username"
            required
            autoComplete="username"
            aria-label="Username"
            placeholder="Username"
          />
          <input
            required
            type="password"
            name="secret"
            aria-label="Password"
            autoComplete="current-password"
            placeholder="Password"
          />
          <button className="primary">
            Continue <ArrowRight />
          </button>
          {warning}
        </form>
      </main>
    );
  const total = Object.values(list.counts).reduce((a, b) => a + b, 0);
  return (
    <>
      <header>
        <Mark />
        <span>Document intelligence</span>
        <span>
          {auth.name} · {auth.role}
        </span>
        <div className="grow" />
        <button
          onClick={async () => {
            try {
              await api("logout", "POST");
              location.reload();
            } catch (e) {
              report(e);
            }
          }}
        >
          <LogOut />
          Sign out
        </button>
      </header>
      <main>
        {warning}
        {pin && (
          <section className="pin">
            <GitCompare />
            Comparing with {pin.name} · {pin.record.source}
            <div className="grow" />
            <button
              onClick={() => {
                hold(null);
                compare(null);
              }}
            >
              <X />
              Clear
            </button>
          </section>
        )}
        {doc ? (
          <>
            <button onClick={() => home(status)}>
              <ArrowLeft />
              Documents
            </button>
            <div className="row">
              <h1>{doc.name}</h1>
              {r && (
                <>
                  <div className="grow" />
                  <button
                    disabled={doc.index === 0}
                    onClick={() => open(doc.id, doc.index - 1)}
                  >
                    <ChevronLeft />
                  </button>
                  {r.source}{" "}
                  <form
                    onSubmit={(e) => {
                      e.preventDefault();
                      open(doc.id, Number(jump) - 1);
                    }}
                  >
                    <input
                      className="jump"
                      aria-label="Go to record"
                      type="number"
                      min="1"
                      max={doc.count}
                      required
                      value={jump}
                      onChange={(e) => setJump(e.target.value)}
                    />{" "}
                    / {doc.count}
                  </form>
                  <button
                    disabled={doc.index + 1 >= doc.count}
                    onClick={() => open(doc.id, doc.index + 1)}
                  >
                    <ChevronRight />
                  </button>
                </>
              )}
            </div>
            {!r ? (
              <section className="card">
                <h2>{statuses[doc.state]}</h2>
                <p>
                  {doc.error || doc.done + " / " + doc.units + " processed"}
                </p>
                <button
                  className="primary"
                  onClick={async () => {
                    try {
                      if (!viewer && doc.state === "failed")
                        await api("documents/" + doc.id + "/retry", "POST");
                      home();
                    } catch (e) {
                      report(e);
                    }
                  }}
                >
                  <RefreshCw />
                  {!viewer && doc.state === "failed"
                    ? "Retry processing"
                    : "Return to progress"}
                </button>
              </section>
            ) : comparison ? (
              <section className="card">
                <div className="row">
                  <h2>
                    {Array.isArray(comparison)
                      ? "File reconciliation"
                      : "Cross-verification"}
                  </h2>
                  {!Array.isArray(comparison) && pin.id !== doc.id && (
                    <button
                      className="outline"
                      onClick={async () => {
                        try {
                          compare(
                            await api(
                              "reconcile?left=" + pin.id + "&right=" + doc.id,
                            ),
                          );
                        } catch (e) {
                          report(e);
                        }
                      }}
                    >
                      Compare entire files
                    </button>
                  )}
                  <button onClick={() => compare(null)}>
                    Close comparison
                  </button>
                </div>
                <div className="compare">
                  <b>
                    {Array.isArray(comparison) ? "Supplier / invoice" : "Field"}
                  </b>
                  <b>{pin.name}</b>
                  <b>{doc.name}</b>
                  <b>Result</b>
                  {Array.isArray(comparison)
                    ? comparison.map((row, i) => (
                        <React.Fragment key={i}>
                          <span>{row.invoice || "Unknown"}</span>
                          <span>
                            {row.left.length
                              ? "Record " + row.left.join(", ")
                              : "—"}
                          </span>
                          <span>
                            {row.right.length
                              ? "Record " + row.right.join(", ")
                              : "—"}
                          </span>
                          <span
                            className={
                              row.status === "match" ? "complete" : "failed"
                            }
                          >
                            {row.status}
                          </span>
                        </React.Fragment>
                      ))
                    : Object.entries(comparison).map(([k, v]) => (
                        <React.Fragment key={k}>
                          <span>{title(k)}</span>
                          {[pin, doc].map((d) => (
                            <span key={d.record.id}>
                              {k === "line_items"
                                ? d.record.data[k]
                                    .map((i) => Object.values(i).join(" · "))
                                    .join("\n")
                                : d.record.data[k] || "—"}
                            </span>
                          ))}
                          <span
                            className={v === "match" ? "complete" : "failed"}
                          >
                            {title(v)}
                          </span>
                        </React.Fragment>
                      ))}
                </div>
              </section>
            ) : (
              <div className="split">
                <div>
                  <section className="card">
                    <div className="row">
                      <h2>Source text</h2>
                      <button
                        className="outline"
                        disabled={doc.dirty || pin?.record.id === r.id}
                        onClick={() =>
                          pin ? verify() : (hold(doc), query(""), home(""))
                        }
                      >
                        <GitCompare />
                        {pin ? "Compare records" : "Compare with…"}
                      </button>
                    </div>
                    {!viewer && (
                      <button onClick={download}>Download original</button>
                    )}
                    <pre>{r.raw || "No readable text"}</pre>
                  </section>
                  <section className="card">
                    <h2>Processing history</h2>
                    {doc.history.map((h, i) => (
                      <p key={i}>
                        {h.created} UTC · {title(h.action)} · {h.actor}
                      </p>
                    ))}
                  </section>
                </div>
                <form onSubmit={save} className="card">
                  <div className="row">
                    <h2>Invoice details</h2>
                    <small>Revision {r.revision}</small>
                  </div>
                  <section className={r.errors.length ? "notice" : "notice ok"}>
                    {r.errors.length
                      ? r.errors.map((x, i) => <div key={i}>{x}</div>)
                      : "All validation checks passed"}
                  </section>
                  <fieldset disabled={viewer}>
                    <div className="fields">
                      {Object.entries(r.data)
                        .filter(([k]) => k !== "line_items")
                        .map(([k, v]) => (
                          <label key={k}>
                            {title(k)}
                            <input
                              value={v || ""}
                              placeholder="Missing"
                              onChange={(e) => edit(k, e.target.value || null)}
                            />
                          </label>
                        ))}
                    </div>
                    <div className="row">
                      <h3>Line items</h3>
                      <button
                        type="button"
                        onClick={() =>
                          edit("line_items", [
                            ...items,
                            {
                              description: null,
                              quantity: null,
                              unit_price: null,
                              amount: null,
                            },
                          ])
                        }
                      >
                        <Plus />
                        Add item
                      </button>
                    </div>
                    {items.map((item, i) => (
                      <div className="line" key={i}>
                        {Object.entries(item).map(([k, v]) => (
                          <label key={k}>
                            {title(k)}
                            <input
                              value={v || ""}
                              onChange={(e) =>
                                edit(
                                  "line_items",
                                  items.map((a, j) =>
                                    i === j
                                      ? { ...a, [k]: e.target.value || null }
                                      : a,
                                  ),
                                )
                              }
                            />
                          </label>
                        ))}
                        <button
                          type="button"
                          aria-label="Remove"
                          onClick={() =>
                            edit(
                              "line_items",
                              items.filter((_, j) => j !== i),
                            )
                          }
                        >
                          <X />
                        </button>
                      </div>
                    ))}
                  </fieldset>
                  {!viewer && (
                    <>
                      <p>
                        Saving confirms you checked the source and any OCR or
                        inferred values.
                      </p>
                      <button className="primary">
                        <ShieldCheck />
                        Save & revalidate
                      </button>
                    </>
                  )}
                </form>
              </div>
            )}
          </>
        ) : (
          <>
            <div className="row">
              <div>
                <h1>Documents</h1>
                <p>Process invoices, resolve issues and compare records.</p>
              </div>
              {!viewer && (
                <div className="row">
                  <label className="merge">
                    <input
                      type="checkbox"
                      checked={combine}
                      onChange={(e) => setCombine(e.target.checked)}
                    />
                    One invoice per PDF
                  </label>
                  <label className="primary">
                    <CloudUpload />
                    Upload files
                    <input
                      hidden
                      type="file"
                      multiple
                      accept=".pdf,.png,.jpg,.jpeg,.tif,.tiff,.csv,.xls,.xlsx"
                      onChange={(e) => {
                        upload(e.target.files);
                        e.target.value = "";
                      }}
                    />
                  </label>
                </div>
              )}
            </div>
            <div className="stats">
              {[
                ["", Files, "All documents"],
                ["active", LoaderCircle, "In progress"],
                ["review", AlertCircle, "Needs review"],
                ["complete", CheckCircle2, "Validated"],
                ["failed", X, "Failed"],
              ].map(([s, Icon, label]) => (
                <button
                  key={s}
                  className={"card " + (status === s ? "selected" : "")}
                  onClick={() => home(s)}
                >
                  <span className={"icon " + (s || "all")}>
                    <Icon />
                  </span>
                  <div>
                    {label}
                    <strong>{s ? list.counts[s] || 0 : total}</strong>
                  </div>
                </button>
              ))}
            </div>
            {!viewer && (
              <label
                className={"drop " + (drag ? "drag" : "")}
                onDragOver={(e) => {
                  e.preventDefault();
                  hover(true);
                }}
                onDragLeave={() => hover(false)}
                onDrop={(e) => {
                  e.preventDefault();
                  hover(false);
                  upload(e.dataTransfer.files);
                }}
              >
                <span className="stack">
                  <FileSpreadsheet />
                  <FileText />
                  <Photo />
                </span>
                <div>
                  {busy ? (
                    "Uploading…"
                  ) : (
                    <>
                      Drop files here or <b>browse</b>
                    </>
                  )}
                  <small>
                    PDF, JPG, PNG, TIFF, XLSX, XLS or CSV · Up to 100 MB each
                  </small>
                </div>
                <input
                  hidden
                  type="file"
                  multiple
                  onChange={(e) => {
                    upload(e.target.files);
                    e.target.value = "";
                  }}
                />
              </label>
            )}
            <section className="table">
              <div className="bar">
                <div className="search">
                  <Search />
                  <input
                    aria-label="Search documents"
                    placeholder={
                      semantic
                        ? "Describe what you’re looking for"
                        : "Search filenames or text"
                    }
                    value={q}
                    onChange={(e) => {
                      query(e.target.value);
                      page(0);
                    }}
                  />
                  {q && (
                    <button
                      onClick={() => {
                        query("");
                        page(0);
                      }}
                    >
                      <X />
                    </button>
                  )}
                </div>
                <div className="toggle">
                  {["Keyword", "Semantic"].map((v, i) => (
                    <button
                      key={i}
                      className={semantic === !!i ? "on" : ""}
                      onClick={() => {
                        mode(!!i);
                        page(0);
                      }}
                    >
                      {v}
                    </button>
                  ))}
                </div>
              </div>
              <div className="grid heads">
                <span>Document name</span>
                <span>Status</span>
                <span>Records</span>
                <span>Uploaded (UTC)</span>
                <span />
              </div>
              {list.items.map((d) => (
                <button
                  className="grid entry"
                  key={d.id}
                  onClick={() => open(d.id, d.index)}
                >
                  <span className="filename">
                    <FileIcon name={d.name} />
                    <div>
                      {d.name}
                      <small>
                        {Math.ceil(d.size / 1024)} KB{" "}
                        {d.score != null ? " · Similarity " + d.score : ""}
                      </small>
                    </div>
                  </span>
                  <span>
                    <span className={"badge " + d.status}>
                      {statuses[d.status]}{" "}
                      {d.status === "processing" && d.units
                        ? d.done + "/" + d.units
                        : ""}
                    </span>
                  </span>
                  <span>{d.count || "—"}</span>
                  <span>{d.created.slice(0, 16)}</span>
                  <ChevronRight />
                </button>
              ))}
              {!list.items.length && (
                <div className="empty">
                  <FolderOpen />
                  <h3>
                    {q || status
                      ? "No matching documents"
                      : "Your workspace is empty"}
                  </h3>
                  {q || status
                    ? "Change your search or filter."
                    : "Upload your first invoice to start processing."}
                </div>
              )}
              <footer>
                {list.total || 0} documents
                <div className="grow" />
                <button disabled={!offset} onClick={() => page(offset - 30)}>
                  <ChevronLeft />
                </button>
                {1 + offset / 30}
                <button
                  disabled={offset + 30 >= list.total}
                  onClick={() => page(offset + 30)}
                >
                  <ChevronRight />
                </button>
              </footer>
            </section>
          </>
        )}
      </main>
    </>
  );
}
createRoot(document.getElementById("root")).render(<App />);
