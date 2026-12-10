import { useEffect, useId, useRef, useState } from "react";
import { api } from "../api/client";
import { Button, ErrorState, LoadingState } from "./ui";
import "../styles/pdf-viewer.css";

const DOCUMENT_ID = /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i;

export function isNavigableCitation(citation) {
  return typeof citation.document_id === "string" && DOCUMENT_ID.test(citation.document_id)
    && Number.isSafeInteger(citation.page_number) && citation.page_number > 0;
}

export function supportsCitationPageJump() {
  // Inline display alone does not establish that the embedded viewer honors
  // PDF page fragments. Offer exact jumps in the configurations tested here.
  const browser = navigator.userAgentData;
  return navigator.pdfViewerEnabled === true && browser?.platform === "Windows" && !browser.mobile
    && browser.brands.some(({ brand }) => brand === "Google Chrome" || brand === "Microsoft Edge");
}

export function PdfViewer({ token, documentId, filename, page, navigation, onClose }) {
  const headingId = useId();
  const heading = useRef(null);
  const [attempt, setAttempt] = useState(0);
  const [result, setResult] = useState(null);
  const current = result?.documentId === documentId && result.token === token && result.attempt === attempt
    ? result : null;
  const canRender = navigator.pdfViewerEnabled === true;
  const jump = page && supportsCitationPageJump();

  useEffect(() => {
    heading.current?.focus();
  }, [documentId, page, navigation]);

  useEffect(() => {
    if (!token) return;
    const controller = new AbortController();
    const { signal } = controller;
    let objectUrl;
    api.getDocumentPdf(token, documentId, signal).then((pdf) => {
      if (signal.aborted) return;
      objectUrl = URL.createObjectURL(pdf);
      setResult({ documentId, token, attempt, url: objectUrl });
    }).catch((error) => {
      if (!signal.aborted) setResult({ documentId, token, attempt, error });
    });
    return () => {
      controller.abort();
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [token, documentId, attempt]);

  const error = current?.error;
  const unavailable = error?.status === 404;
  const unauthorized = !token || error?.status === 401 || error?.status === 403;
  const frameUrl = current?.url && `${current.url}${jump ? `#page=${page}` : ""}`;

  return (
    <section className="pdf-viewer" aria-labelledby={headingId}>
      <header className="pdf-viewer-header">
        <h2 id={headingId} ref={heading} tabIndex={-1} title={filename}>{filename}</h2>
        <Button onClick={onClose}>Close PDF</Button>
      </header>
      {page && <p className="pdf-viewer-note">Cited physical PDF page {page}.</p>}
      {unauthorized ? <ErrorState>Sign in with an account that can access this PDF.</ErrorState>
        : unavailable ? <ErrorState>The original PDF is unavailable.</ErrorState>
        : error ? <>
          <ErrorState>Could not load this PDF. Please try again.</ErrorState>
          <Button onClick={() => setAttempt((value) => value + 1)}>Retry PDF</Button>
        </>
        : !frameUrl ? <LoadingState>Loading PDF…</LoadingState>
        : <>
          <div className="pdf-viewer-tools">
            <a className="ui-button" href={current.url} download={filename}>Download PDF</a>
          </div>
          {!canRender ? <p className="pdf-viewer-note">Download to open this PDF{page ? ` and go to page ${page}` : ""}.</p>
            : <>
              {page && !jump && <p className="pdf-viewer-note">Use the viewer controls to go to page {page}.</p>}
              <iframe className="pdf-viewer-frame" key={`${frameUrl}:${navigation ?? 0}`}
                src={frameUrl} title={`PDF: ${filename}`} />
            </>}
        </>}
    </section>
  );
}

export function PdfViewerDialog({ token, documentId, filename, onClose }) {
  const dialog = useRef(null);
  useEffect(() => {
    if (!dialog.current.open) dialog.current.showModal();
  }, []);

  return (
    <dialog ref={dialog} className="pdf-viewer-dialog" aria-label="PDF preview" onClose={onClose}>
      <PdfViewer token={token} documentId={documentId} filename={filename} onClose={() => dialog.current.close()} />
    </dialog>
  );
}
