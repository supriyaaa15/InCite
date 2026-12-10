import { useEffect, useId, useRef, useState } from "react";
import { Button, ErrorState } from "./ui";

export default function CollectionDialog({ collection, document, chatSession, rename = false, onSubmit, onClose }) {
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
  const deleting = !rename && Boolean(collection || document || chatSession);
  const maxLength = chatSession ? 120 : 200;
  const inputLabel = chatSession ? "Chat title" : "Collection name";
  const initialValue = rename ? (chatSession?.title ?? collection?.name ?? "") : "";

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
      if (length < 1 || length > maxLength) {
        setValidationError(length < 1 ? `Enter a ${inputLabel.toLowerCase()}.` : `Use ${maxLength} characters or fewer.`);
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

  const resource = chatSession ? "chat" : document ? "document" : "collection";
  const submitText = rename ? "Save changes" : deleting ? `Delete ${resource}` : "Create collection";
  const pendingText = rename ? "Saving changes…" : deleting ? "Requesting deletion..." : "Creating collection...";
  const title = rename ? `Rename ${resource}` : deleting ? `Delete this ${resource}?` : "New collection";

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
      {deleting && chatSession && (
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
      {deleting && collection && (
        <p id={description}>
          <strong>{collection.name}</strong> will disappear from your library and search.
          Its PDFs and indexed content are scheduled for cleanup. Existing chats are kept.
          This request cannot be undone.
        </p>
      )}
      {!deleting && <p id={description}>{rename
        ? `Choose how this ${resource} appears in InCite.`
        : "Keep related PDFs together in a collection."}</p>}

      {requestError && <ErrorState>{requestError}</ErrorState>}
      <form onSubmit={submit} noValidate aria-busy={submitting}>
        {!deleting && (
          <div className="library-dialog-field">
            <label htmlFor={inputId}>{inputLabel}</label>
            <input
              id={inputId}
              ref={input}
              type="text"
              defaultValue={initialValue}
              required
              readOnly={submitting}
              aria-invalid={validationError ? true : undefined}
              aria-describedby={`${inputId}-hint`}
              onChange={() => { setValidationError(null); setRequestError(null); }}
            />
            <p id={`${inputId}-hint`} className={validationError ? "library-field-error" : undefined}
              role={validationError ? "alert" : undefined}>
              {validationError || `Up to ${maxLength} characters.`}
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
