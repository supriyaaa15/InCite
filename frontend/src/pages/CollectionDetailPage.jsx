import { useEffect, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api } from "../api/client";
import { useAuth } from "../context/AuthContext";
import CollectionDialog from "../components/CollectionDialog";
import { PdfViewerDialog } from "../components/PdfViewer";
import { Button, EmptyState, ErrorState, LoadingState } from "../components/ui";
import "../styles/documents.css";

const POLL_INTERVAL_MS = 3000;

function DocumentIcon({ upload = false }) {
  return (
    <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor"
      strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M6 3h8l4 4v14H6zM14 3v5h4" />
      {upload ? <path d="M12 17v-6m-3 3 3-3 3 3" /> : <path d="M9 12h6m-6 4h6" />}
    </svg>
  );
}

function DocumentRow({ item, onDelete, onView }) {
  const [hovered, setHovered] = useState(false);
  const [focused, setFocused] = useState(false);
  const [dismissed, setDismissed] = useState(false);
  const showFilename = (hovered || focused) && !dismissed;

  useEffect(() => {
    if (!showFilename) return;
    function dismissOnEscape(event) {
      if (event.key === "Escape") setDismissed(true);
    }
    window.addEventListener("keydown", dismissOnEscape);
    return () => window.removeEventListener("keydown", dismissOnEscape);
  }, [showFilename]);

  return (
    <li className={`document-library-row document-library-row--${item.status}`}>
      <span className="document-library-icon"><DocumentIcon /></span>
      <div className="document-library-file">
        <div className="document-library-filename"
          onPointerEnter={() => { setHovered(true); setDismissed(false); }}
          onPointerLeave={() => setHovered(false)}
        >
          <h3 tabIndex={0}
            onFocus={() => { setFocused(true); setDismissed(false); }}
            onBlur={() => setFocused(false)}
          >{item.filename}</h3>
          {showFilename && <span className="document-filename-tooltip" aria-hidden="true">{item.filename}</span>}
        </div>
        <p>{item.page_count == null ? "PDF" : `PDF · ${item.page_count} ${item.page_count === 1 ? "page" : "pages"}`}</p>
      </div>
      <span className={`status-badge status-${item.status}`}>{item.status}</span>
      <div className="document-library-actions">
        {item.status === "ready" && <Button aria-label={`View PDF: ${item.filename}`} onClick={() => onView(item)}>
          View PDF
        </Button>}
        <Button className="document-library-delete" aria-label={`Delete ${item.filename}`} onClick={() => onDelete(item)}>
          Delete
        </Button>
      </div>
      {item.status === "failed" && (
        <p className="document-library-failure">{item.error_message || "This PDF could not be processed."}</p>
      )}
    </li>
  );
}

function CollectionDocuments({ collectionId, token }) {
  const [collection, setCollection] = useState(null);
  const [documents, setDocuments] = useState([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState(null);
  const [loadAttempt, setLoadAttempt] = useState(0);
  const [pollError, setPollError] = useState(null);
  const [uploading, setUploading] = useState(false);
  const [uploadError, setUploadError] = useState(null);
  const [notice, setNotice] = useState("");
  const [dragging, setDragging] = useState(false);
  const [search, setSearch] = useState("");
  const [deleteTarget, setDeleteTarget] = useState(null);
  const [preview, setPreview] = useState(null);
  const fileInput = useRef(null);
  const documentsHeading = useRef(null);
  const mutations = useRef(null);
  const uploadInFlight = useRef(false);
  const deletionAccepted = useRef(false);
  const dragDepth = useRef(0);

  useEffect(() => setPreview(null), [token]);

  useEffect(() => {
    const controller = new AbortController();
    mutations.current = controller;
    return () => controller.abort();
  }, []);

  useEffect(() => {
    document.title = collection ? `${collection.name} · InCite` : "InCite";
  }, [collection]);

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    Promise.all([
      api.getCollection(token, collectionId, signal),
      api.listDocuments(token, collectionId, signal),
    ]).then(([summary, items]) => {
      if (signal.aborted) return;
      setCollection(summary);
      setDocuments(items);
      setLoading(false);
    }).catch((error) => {
      if (signal.aborted) return;
      setLoadError(error.message);
      setLoading(false);
      controller.abort();
    });
    return () => controller.abort();
  }, [token, collectionId, loadAttempt]);

  const processingIds = documents.filter((item) => item.status === "processing").map((item) => item.id).join(",");
  useEffect(() => {
    if (!processingIds || pollError) return;
    const controller = new AbortController();
    const { signal } = controller;
    const ids = new Set(processingIds.split(","));
    let timer = setTimeout(check, POLL_INTERVAL_MS);

    async function check() {
      try {
        const latest = await api.listDocuments(token, collectionId, signal);
        if (signal.aborted) return;
        const updates = new Map(latest.filter((item) => ids.has(item.id)).map((item) => [item.id, item]));
        // Merge only the rows this poll started with. A concurrent upload or
        // accepted deletion must not be overwritten by an older list response.
        setDocuments((current) => current.flatMap((item) => (
          item.status === "processing" && ids.has(item.id) ? updates.get(item.id) ?? [] : item
        )));
        if ([...updates.values()].some((item) => item.status === "processing")) {
          timer = setTimeout(check, POLL_INTERVAL_MS);
        }
      } catch (error) {
        if (!signal.aborted) setPollError(error.message);
      }
    }

    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [collectionId, token, processingIds, pollError]);

  function openPicker() {
    if (!uploadInFlight.current) fileInput.current.click();
  }

  async function upload(files) {
    if (!files.length || uploadInFlight.current) return;
    setUploadError(null);
    setNotice("");
    if (files.length !== 1) {
      setUploadError("Choose one PDF at a time.");
      return;
    }

    const [file] = files;
    const mime = file.type.split(";")[0].trim().toLowerCase();
    if (mime !== "application/pdf" && !file.name.toLowerCase().endsWith(".pdf")) {
      setUploadError("Choose a PDF file.");
      return;
    }

    const { signal } = mutations.current;
    uploadInFlight.current = true;
    setUploading(true);
    try {
      const item = await api.uploadDocument(token, collectionId, file, signal);
      if (signal.aborted) return;
      setDocuments((current) => [item, ...current.filter((document) => document.id !== item.id)]);
      setNotice("PDF uploaded.");
    } catch (error) {
      if (!signal.aborted) setUploadError(error.message);
    } finally {
      uploadInFlight.current = false;
      if (!signal.aborted) setUploading(false);
    }
  }

  async function deleteDocument() {
    const { signal } = mutations.current;
    await api.deleteDocument(token, deleteTarget.id, signal);
    if (signal.aborted) return;
    deletionAccepted.current = true;
    setDocuments((current) => current.filter((item) => item.id !== deleteTarget.id));
    setNotice("Deletion requested. File and index cleanup is pending.");
  }

  if (loading) return <LoadingState>Loading collection…</LoadingState>;
  if (loadError) return (
    <div className="document-library">
      <ErrorState>Could not load this collection. {loadError}</ErrorState>
      <Button onClick={() => {
        setLoading(true);
        setLoadError(null);
        setLoadAttempt((attempt) => attempt + 1);
      }}>Retry loading</Button>
    </div>
  );

  const query = search.trim().toLowerCase();
  const visibleDocuments = documents.filter((item) => item.filename.toLowerCase().includes(query));
  const ready = documents.filter((item) => item.status === "ready").length;
  const processing = documents.filter((item) => item.status === "processing").length;
  const failed = documents.filter((item) => item.status === "failed").length;

  return (
    <div className="document-library">
      <header className="document-library-header">
        <div>
          <h1>{collection.name}</h1>
          <p>Manage your PDFs and open the workspace to ask questions about them.</p>
        </div>
        <div className="document-library-actions">
          <Button onClick={openPicker} disabled={uploading}>Upload PDF</Button>
          <Link className="ui-button library-primary document-workspace-link" to={`/collections/${collectionId}/chat`}>
            Open workspace <span aria-hidden="true">↗</span>
          </Link>
        </div>
      </header>

      <dl className="document-library-totals" aria-label="Document counts">
        <div><dt>Documents</dt><dd>{documents.length}</dd></div>
        <div><dt>Ready</dt><dd>{ready}</dd></div>
        <div><dt>Processing</dt><dd>{processing}</dd></div>
        <div><dt>Failed</dt><dd>{failed}</dd></div>
      </dl>

      <section className="document-upload" aria-labelledby="document-upload-heading">
        <div
          className={`document-dropzone${dragging ? " document-dropzone--active" : ""}`}
          onDragEnter={(event) => {
            if (!event.dataTransfer.types.includes("Files")) return;
            event.preventDefault();
            dragDepth.current += 1;
            if (!uploadInFlight.current) setDragging(true);
          }}
          onDragOver={(event) => {
            if (!event.dataTransfer.types.includes("Files")) return;
            event.preventDefault();
            event.dataTransfer.dropEffect = uploadInFlight.current ? "none" : "copy";
          }}
          onDragLeave={() => {
            dragDepth.current = Math.max(0, dragDepth.current - 1);
            if (!dragDepth.current) setDragging(false);
          }}
          onDrop={(event) => {
            event.preventDefault();
            dragDepth.current = 0;
            setDragging(false);
            void upload(Array.from(event.dataTransfer.files));
          }}
        >
          <span className="document-library-icon"><DocumentIcon upload /></span>
          <div className="document-upload-copy">
            <h2 id="document-upload-heading">Add a PDF</h2>
            <p id="document-upload-hint">Drag a PDF here or choose a file. One PDF at a time, up to 20 MB by default.</p>
          </div>
          <input hidden type="file" accept=".pdf,application/pdf" ref={fileInput} aria-label="Choose a PDF"
            onChange={(event) => {
              const files = Array.from(event.target.files);
              event.target.value = "";
              void upload(files);
            }}
          />
          <Button onClick={openPicker} disabled={uploading} aria-describedby="document-upload-hint">
            {uploading ? "Uploading…" : "Choose PDF"}
          </Button>
        </div>
        {uploadError && <ErrorState>{uploadError}</ErrorState>}
        <p className="document-library-notice" role="status">{uploading ? "Uploading PDF…" : notice}</p>
      </section>

      <section aria-labelledby="document-list-heading">
        <div className="document-library-list-heading">
          <h2 id="document-list-heading" ref={documentsHeading} tabIndex={-1}>Documents</h2>
          {documents.length > 0 && (
            <label className="document-library-search">
              <span className="library-visually-hidden">Search documents by filename</span>
              <input type="search" placeholder="Search documents…" value={search}
                onChange={(event) => setSearch(event.target.value)} />
            </label>
          )}
        </div>
        {processing > 0 && pollError && (
          <div className="document-poll-error">
            <ErrorState>Could not refresh document statuses. {pollError}</ErrorState>
            <Button onClick={() => setPollError(null)}>Retry status updates</Button>
          </div>
        )}
        {documents.length === 0 ? (
          <EmptyState>No PDFs in this collection yet. Add a PDF to get started.</EmptyState>
        ) : visibleDocuments.length === 0 ? (
          <div className="document-no-results">
            <EmptyState>No documents match your search.</EmptyState>
            <Button onClick={() => setSearch("")}>Clear search</Button>
          </div>
        ) : (
          <ul className="document-library-list">
            {visibleDocuments.map((item) => <DocumentRow key={item.id} item={item} onDelete={setDeleteTarget}
              onView={(document) => setPreview({ document, token })} />)}
          </ul>
        )}
      </section>

      {preview && preview.token === token && (
        <PdfViewerDialog key={preview.document.id} token={token}
          documentId={preview.document.id} filename={preview.document.filename}
          onClose={() => setPreview(null)} />
      )}
      {deleteTarget && (
        <CollectionDialog document={deleteTarget} onSubmit={deleteDocument} onClose={() => {
          setDeleteTarget(null);
          if (deletionAccepted.current) {
            deletionAccepted.current = false;
            documentsHeading.current?.focus();
          }
        }} />
      )}
    </div>
  );
}

export default function CollectionDetailPage() {
  const { collectionId } = useParams();
  const { token } = useAuth();
  return <CollectionDocuments key={collectionId} collectionId={collectionId} token={token} />;
}
