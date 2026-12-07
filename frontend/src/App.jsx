import { useCallback, useEffect, useState } from "react";
import { listFiles, uploadFile } from "./api.js";

const MAX_FILE_BYTES = 10 * 1024 * 1024;
const ACCEPT_TYPES =
  "image/jpeg,image/png,image/gif,image/webp,application/pdf,text/plain,text/markdown,text/csv,.md,.csv";

function formatSize(bytes) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

export default function App() {
  const [files, setFiles] = useState([]);
  const [status, setStatus] = useState("");
  const [busy, setBusy] = useState(false);
  const [dragging, setDragging] = useState(false);

  const refresh = useCallback(async () => {
    try {
      const latest = await listFiles();
      setFiles(latest);
      return latest;
    } catch (e) {
      setStatus(e.message);
      return null;
    }
  }, []);

  useEffect(() => {
    refresh();
  }, [refresh]);

  async function handleFile(file) {
    if (!file || busy) return;
    if (file.size === 0) {
      setStatus("Error: File is empty.");
      return;
    }
    if (file.size > MAX_FILE_BYTES) {
      setStatus(`Error: File exceeds ${formatSize(MAX_FILE_BYTES)} limit.`);
      return;
    }

    setBusy(true);
    setStatus(`Uploading ${file.name}...`);
    try {
      const key = await uploadFile(file);
      setStatus("Uploaded! Waiting for processing...");

      let match = null;
      for (let i = 0; i < 10; i++) {
        await new Promise((r) => setTimeout(r, 1500));
        const latest = await refresh();
        match = latest?.find((f) => f.id === key);
        if (match) break;
      }

      if (!match) {
        setStatus("Uploaded! Still processing — click Refresh shortly.");
      } else if (match.status === "failed") {
        setStatus(`Processing failed: ${match.error || "Unknown error"}`);
      } else if (match.status === "unsupported") {
        setStatus("Uploaded, but file type is unsupported.");
      } else {
        setStatus("Processed successfully.");
      }
    } catch (err) {
      setStatus(`Error: ${err.message}`);
    } finally {
      setBusy(false);
    }
  }

  function onChange(e) {
    const file = e.target.files[0];
    e.target.value = "";
    handleFile(file);
  }

  function onDragOver(e) {
    e.preventDefault();
    if (!busy) setDragging(true);
  }

  function onDragLeave(e) {
    e.preventDefault();
    setDragging(false);
  }

  function onDrop(e) {
    e.preventDefault();
    setDragging(false);
    if (!busy) handleFile(e.dataTransfer.files[0]);
  }

  return (
    <main className="container">
      <h1>Serverless Document Pipeline</h1>
      <p className="sub">
        Upload an image, PDF or text file. S3 triggers a Lambda that processes it and stores the
        result in DynamoDB.
      </p>

      <label
        className={`drop ${busy ? "disabled" : ""} ${dragging ? "dragging" : ""}`}
        onDragOver={onDragOver}
        onDragLeave={onDragLeave}
        onDrop={onDrop}
      >
        <input
          type="file"
          accept={ACCEPT_TYPES}
          onChange={onChange}
          disabled={busy}
        />
        {busy ? "Working..." : "Drag & drop or click to choose a file (max 10 MB)"}
      </label>
      {status && <p className="status">{status}</p>}

      <div className="header-row">
        <h2>Processed files</h2>
        <button onClick={refresh}>Refresh</button>
      </div>

      {files.length === 0 && <p className="sub">Nothing here yet.</p>}

      <ul className="list">
        {files.map((f) => (
          <li key={f.id} className="card">
            {f.thumbnail_url && <img src={f.thumbnail_url} alt={f.filename} />}
            <div className="body">
              <strong>{f.filename}</strong>
              <span className={`badge ${f.status}`}>{f.status}</span>
              <div className="meta">
                {f.kind} · {formatSize(f.size)} · {new Date(f.processed_at * 1000).toLocaleString()}
              </div>
              {f.text_preview && <pre>{f.text_preview.slice(0, 400)}</pre>}
              {f.error && <div className="meta error">{f.error}</div>}
            </div>
          </li>
        ))}
      </ul>
    </main>
  );
}
