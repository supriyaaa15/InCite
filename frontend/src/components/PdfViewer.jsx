import { useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import { api } from "../api/client";
import { projectVisualBox, verifiedVisualBox, visualRegion } from "./pdfVisualRegion";
import { Button, ErrorState, LoadingState } from "./ui";
import "../styles/pdf-viewer.css";

const DOCUMENT_ID = /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i;
const MAX_CANVAS_PIXELS = 8_000_000;
const MAX_CANVAS_EDGE = 4096;
const ZOOM_LEVELS = [0.5, 0.75, 1, 1.25, 1.5, 2, 3];
const FIT_WIDTH = 2;

export function isNavigableCitation(citation) {
  return typeof citation.document_id === "string" && DOCUMENT_ID.test(citation.document_id)
    && Number.isSafeInteger(citation.page_number) && citation.page_number > 0;
}

async function loadRenderer() {
  const [pdfjs, worker] = await Promise.all([
    import("pdfjs-dist/legacy/build/pdf.mjs"),
    import("pdfjs-dist/legacy/build/pdf.worker.min.mjs?url"),
  ]);
  pdfjs.GlobalWorkerOptions.workerSrc = worker.default;
  return pdfjs;
}

function usePdf(token, documentId, attempt) {
  const [result, setResult] = useState(null);
  useEffect(() => {
    if (!token) return;
    const controller = new AbortController();
    const { signal } = controller;
    let task;
    let url;

    async function load() {
      const pdf = await api.getDocumentPdf(token, documentId, signal);
      if (signal.aborted) return;
      url = URL.createObjectURL(pdf);
      setResult({ token, documentId, attempt, url });
      const [pdfjs, data] = await Promise.all([loadRenderer(), pdf.arrayBuffer()]);
      if (signal.aborted) return;
      task = pdfjs.getDocument({
        data,
        enableXfa: false,
        useWasm: false,
        useWorkerFetch: false,
        maxImageSize: 16_000_000,
        canvasMaxAreaInBytes: 32_000_000,
      });
      const document = await task.promise;
      if (!signal.aborted) setResult({ token, documentId, attempt, document, url, pdf });
    }

    load().catch((error) => {
      if (!signal.aborted) setResult({ token, documentId, attempt, error, url });
    });
    return () => {
      controller.abort();
      if (task) void task.destroy().catch(() => {});
      if (url) URL.revokeObjectURL(url);
    };
  }, [token, documentId, attempt]);

  return result && result.token === token && result.documentId === documentId && result.attempt === attempt ? result : null;
}

function releaseCanvas(canvas) {
  if (!canvas) return;
  canvas.remove();
  canvas.width = 0;
  canvas.height = 0;
}

function PdfPage({ document, page, zoom, box }) {
  const viewport = useRef(null);
  const output = useRef(null);
  const highlight = useRef(null);
  const displayed = useRef(null);
  const [width, setWidth] = useState(0);
  const [result, setResult] = useState(null);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const observer = new ResizeObserver(([entry]) => setWidth(Math.floor(entry.contentRect.width)));
    observer.observe(viewport.current);
    return () => {
      observer.disconnect();
      releaseCanvas(displayed.current);
      displayed.current = null;
    };
  }, []);

  useLayoutEffect(() => {
    const canvas = result?.canvas;
    if (!canvas || displayed.current === canvas) return;
    releaseCanvas(displayed.current);
    output.current.replaceChildren(canvas);
    displayed.current = canvas;
  }, [result]);

  useEffect(() => {
    if (!width) return;
    let disposed = false;
    let loadedPage;
    let task;
    const canvas = window.document.createElement("canvas");
    canvas.setAttribute("role", "img");
    canvas.setAttribute("aria-label", `Physical PDF page ${page}`);

    async function render() {
      loadedPage = await document.getPage(page);
      if (disposed) {
        loadedPage.cleanup();
        return;
      }
      const natural = loadedPage.getViewport({ scale: 1 });
      const size = loadedPage.getViewport({ scale: width * zoom / natural.width });
      if (!(size.width > 0 && size.height > 0 && Number.isFinite(size.width * size.height))) {
        throw new Error("Invalid PDF page size");
      }
      const density = Math.min(window.devicePixelRatio || 1, 2,
        MAX_CANVAS_EDGE / size.width, MAX_CANVAS_EDGE / size.height,
        Math.sqrt(MAX_CANVAS_PIXELS / (size.width * size.height)));
      canvas.width = Math.max(1, Math.floor(size.width * density));
      canvas.height = Math.max(1, Math.floor(size.height * density));
      canvas.style.width = `${size.width}px`;
      canvas.style.height = `${size.height}px`;
      task = loadedPage.render({
        canvas,
        viewport: size,
        transform: [canvas.width / size.width, 0, 0, canvas.height / size.height, 0, 0],
        annotationMode: 0,
      });
      await task.promise;
      if (disposed) return;
      setResult({ canvas, size, view: loadedPage.view, userUnit: loadedPage.userUnit });
    }

    render().catch(() => {
      if (!disposed) setResult((current) => ({ ...current, failed: true }));
    });
    return () => {
      disposed = true;
      task?.cancel();
      loadedPage?.cleanup();
      if (displayed.current !== canvas) releaseCanvas(canvas);
    };
  }, [document, page, width, zoom, attempt]);

  const bounds = result?.size && box
    ? projectVisualBox(box, result.view, result.userUnit, result.size) : null;

  useEffect(() => {
    if (!bounds || !highlight.current) return;
    const container = viewport.current;
    const area = container.getBoundingClientRect();
    const figure = highlight.current.getBoundingClientRect();
    const align = (start, end, edge, span) => start < edge || end > edge + span
      ? (start + end) / 2 - edge - span / 2 : 0;
    container.scrollBy(align(figure.left, figure.right, area.left, container.clientWidth),
      align(figure.top, figure.bottom, area.top, container.clientHeight));
  }, [bounds?.left, bounds?.top, bounds?.width, bounds?.height]);

  return (
    <div className="pdf-viewer-scroll" ref={viewport} tabIndex={0} aria-label="PDF page area">
      {!result ? <LoadingState>Rendering page {page}…</LoadingState>
        : result.failed && <ErrorState>
          Could not render page {page}. Use Download PDF to open the original.
          <Button onClick={() => setAttempt(attempt + 1)}>Retry page</Button>
        </ErrorState>}
      <div className="pdf-viewer-output">
        <div ref={output} />
        {bounds && <div ref={highlight} className="pdf-viewer-figure" style={bounds}
          role="img" aria-label="Figure region supplied to the vision model">
          <span aria-hidden="true">Cited figure</span>
        </div>}
      </div>
    </div>
  );
}

function PageInput({ page, count, onPage }) {
  const [value, setValue] = useState(String(page));
  const number = Number(value);
  const valid = /^\d+$/.test(value) && Number.isSafeInteger(number) && number >= 1 && number <= count;
  return (
    <form className="pdf-viewer-controls" onSubmit={(event) => {
      event.preventDefault();
      if (valid) {
        setValue(String(number));
        onPage(number);
      }
    }}>
      <label>Page <input type="text" inputMode="numeric" value={value} size={4}
        aria-invalid={!valid} aria-label={`Physical page number, 1 through ${count}`}
        onChange={(event) => setValue(event.target.value)} /></label>
      <span>of {count}</span>
      <Button type="submit" disabled={!valid}>Go</Button>
      {!valid && <span role="status">Enter 1–{count}.</span>}
    </form>
  );
}

function PdfReader({ document, pdf, citation, citationPages, figureCitations }) {
  const count = document.numPages;
  const citedPage = citation.page_number;
  const initial = citedPage && citedPage <= count ? citedPage : 1;
  const [page, setPage] = useState(initial);
  const [selected, setSelected] = useState(citation);
  const [verification, setVerification] = useState(null);
  const [zoom, setZoom] = useState(FIT_WIDTH);
  const pages = citationPages.filter((number) => number <= count);
  const figures = figureCitations.filter((item) => item.page_number <= count);
  const selectedId = visualRegion(selected)?.visual_id;
  const box = selected?.page_number === page && verification?.citation === selected
    && verification.pdf === pdf ? verification.box : null;

  useEffect(() => {
    if (!selected || !visualRegion(selected)) return;
    let current = true;
    verifiedVisualBox(pdf, selected).then((verified) => {
      if (current) setVerification({ pdf, citation: selected, box: verified });
    }).catch(() => {}); // The PDF remains readable when the browser cannot verify a region.
    return () => { current = false; };
  }, [pdf, selected]);

  function navigatePage(next) {
    if (next !== page) setSelected(null);
    setPage(next);
  }

  function navigateFigure(next) {
    setSelected(next);
    setPage(next.page_number);
  }
  return (
    <>
      {citedPage > count && <ErrorState>The cited physical page {citedPage} is outside this {count}-page PDF. Showing page 1.</ErrorState>}
      <div className="pdf-viewer-toolbar">
        <div className="pdf-viewer-controls" role="group" aria-label="Page navigation">
          <Button aria-label="Previous page" disabled={page <= 1} onClick={() => navigatePage(page - 1)}>‹</Button>
          <PageInput key={page} page={page} count={count} onPage={navigatePage} />
          <Button aria-label="Next page" disabled={page >= count} onClick={() => navigatePage(page + 1)}>›</Button>
        </div>
        <div className="pdf-viewer-controls" role="group" aria-label="PDF zoom">
          <Button aria-label="Zoom out" disabled={zoom === 0} onClick={() => setZoom(zoom - 1)}>−</Button>
          <Button aria-label="Zoom in" disabled={zoom === ZOOM_LEVELS.length - 1} onClick={() => setZoom(zoom + 1)}>+</Button>
          <Button aria-pressed={zoom === FIT_WIDTH} onClick={() => setZoom(FIT_WIDTH)}>Fit width</Button>
          <span role="status">{Math.round(ZOOM_LEVELS[zoom] * 100)}%</span>
        </div>
        {pages.length > 1 && <label className="pdf-viewer-controls">Cited page
          <select value={pages.includes(page) ? page : ""} onChange={(event) => navigatePage(Number(event.target.value))}>
            <option value="" disabled>Select a page</option>
            {pages.map((number) => <option key={number} value={number}>{number}</option>)}
          </select>
        </label>}
        {figures.length > 1 ? <label className="pdf-viewer-controls">Cited figure
          <select value={selectedId ?? ""} onChange={(event) => {
            const next = figures.find((item) => item.visual_region.visual_id === event.target.value);
            if (next) navigateFigure(next);
          }}>
            <option value="" disabled>Select a figure</option>
            {figures.map((item, index) => <option key={item.visual_region.visual_id} value={item.visual_region.visual_id}>
              Figure {index + 1} · page {item.page_number}
            </option>)}
          </select>
        </label> : figures.length === 1 && <Button onClick={() => navigateFigure(figures[0])}>Show cited figure</Button>}
      </div>
      <PdfPage key={page} document={document} page={page} zoom={ZOOM_LEVELS[zoom]} box={box} />
    </>
  );
}

export function PdfViewerDialog({ token, documentId, filename, page, citation = { page_number: page }, navigation, citationPages = [], figureCitations = [], onClose }) {
  const dialog = useRef(null);
  const headingId = useId();
  const [expanded, setExpanded] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const result = usePdf(token, documentId, attempt);
  const error = result?.error;

  useEffect(() => {
    if (!dialog.current.open) dialog.current.showModal();
  }, []);

  return (
    <dialog ref={dialog} className={`pdf-viewer-dialog${expanded ? " is-expanded" : ""}`}
      aria-labelledby={headingId} onClose={onClose}>
      <section className="pdf-viewer">
        <header className="pdf-viewer-header">
          <details className="pdf-viewer-filename">
            <summary id={headingId} title={filename}>{filename}</summary>
            <p>{filename}</p>
          </details>
          <div className="pdf-viewer-controls">
            {result?.url && <a className="ui-button" href={result.url} download={filename}>Download PDF</a>}
            <Button aria-pressed={expanded} onClick={() => setExpanded(!expanded)}>
              {expanded ? "Exit full screen" : "Full screen"}
            </Button>
            <Button onClick={() => dialog.current.close()}>Close PDF</Button>
          </div>
        </header>
        {!token || error?.status === 401 || error?.status === 403
          ? <ErrorState>Sign in with an account that can access this PDF.</ErrorState>
          : error?.status === 404 ? <ErrorState>The original PDF is unavailable.</ErrorState>
          : error ? <ErrorState>
            Could not open this PDF. Try again or download the original if available.
            <Button onClick={() => setAttempt(attempt + 1)}>Retry PDF</Button>
          </ErrorState>
          : !result?.document ? <LoadingState>Loading PDF…</LoadingState>
          : <PdfReader key={navigation} document={result.document} pdf={result.pdf} citation={citation}
            citationPages={citationPages} figureCitations={figureCitations} />}
      </section>
    </dialog>
  );
}
