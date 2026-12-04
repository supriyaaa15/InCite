import { useEffect, useId, useRef, useState } from "react";
import { Button, ErrorState } from "./ui";

export default function CollectionDialog({ collection, document, chatSession, onSubmit, onClose }) {
  const heading = useId();
  const description = useId();
  const inputId = useId();
  const dialog = useRef(null);
  const input = useRef(null);
  const inFlight = useRef(false);
  const mounted = useRef(false);
  const [submitting, setSubmitting] = useState(false);
  const [validationError, setValidationError] = useState(null);
  const [requestError, setRequestError] = useState(null);
  const deleting = Boolean(collection || document || chatSession);

  useEffect(() => {
    mounted.current = true;
    const element = dialog.current;
    if (!element.open) element.showModal();
    input.current?.focus();
    return () => { mounted.current = false; };
  }, []);

  async function submit(event) {
    event.preventDefault();
    if (inFlight.current) return;

    const name = deleting ? null : input.current.value.trim();
    if (!deleting) {
      const length = Array.from(name).length;
      if (length < 1 || length > 200) {
        setValidationError(length < 1 ? "Enter a collection name." : "Use 200 characters or fewer.");
        input.current.focus();
        return;
      }
    }

    inFlight.current = true;
    setSubmitting(true);
    setRequestError(null);
    try {
      await onSubmit(name);
      if (mounted.current) dialog.current.close();
    } catch (error) {
      if (mounted.current) setRequestError(error.message);
    } finally {
      inFlight.current = false;
      if (mounted.current) setSubmitting(false);
    }
  }

  const submitText = chatSession ? "Delete chat" : document ? "Delete document" : deleting ? "Delete collection" : "Create collection";
  const pendingText = chatSession ? "Deleting chat…" : deleting ? "Requesting deletion..." : "Creating collection...";
  const title = chatSession ? "Delete this chat?" : document ? "Delete this document?" : deleting ? "Delete this collection?" : "New collection";

  return (
    <dialog
      ref={dialog}
      className="library-dialog"
      aria-labelledby={heading}
      aria-describedby={description}
      onClose={onClose}
      onCancel={(event) => { if (inFlight.current) event.preventDefault(); }}
    >
      <h2 id={heading}>{title}</h2>
      {chatSession && (
        <p id={description}>
          <strong className="library-dialog-filename">{chatSession.title || "Untitled chat"}</strong> and its
          messages will be deleted. This cannot be undone.
        </p>
      )}
      {document && (
        <p id={description}>
          <strong className="library-dialog-filename">{document.filename}</strong> will be removed from this
          collection and excluded from retrieval. The PDF and its indexed content are scheduled for
          cleanup. Existing chats are kept. This request cannot be undone.
        </p>
      )}
      {collection && (
        <p id={description}>
          <strong>{collection.name}</strong> will disappear from your library and search.
          Its PDFs and indexed content are scheduled for cleanup. Existing chats are kept.
          This request cannot be undone.
        </p>
      )}
      {!deleting && <p id={description}>Keep related PDFs together in a collection.</p>}

      {requestError && <ErrorState>{requestError}</ErrorState>}
      <form onSubmit={submit} noValidate aria-busy={submitting}>
        {!deleting && (
          <div className="library-dialog-field">
            <label htmlFor={inputId}>Collection name</label>
            <input
              id={inputId}
              ref={input}
              type="text"
              required
              readOnly={submitting}
              aria-invalid={validationError ? true : undefined}
              aria-describedby={`${inputId}-hint`}
              onChange={() => { setValidationError(null); setRequestError(null); }}
            />
            <p id={`${inputId}-hint`} className={validationError ? "library-field-error" : undefined}
              role={validationError ? "alert" : undefined}>
              {validationError || "Up to 200 characters."}
            </p>
          </div>
        )}
        <div className="library-dialog-actions">
          <Button disabled={submitting} onClick={() => { if (!inFlight.current) dialog.current.close(); }}>Cancel</Button>
          <Button className={deleting ? "library-danger" : "library-primary"} type="submit" disabled={submitting}>
            {submitting ? pendingText : submitText}
          </Button>
        </div>
      </form>
      <span className="library-visually-hidden" role="status">{submitting ? pendingText : ""}</span>
    </dialog>
  );
}
