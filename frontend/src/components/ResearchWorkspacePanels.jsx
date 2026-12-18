import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import AccountFooter from "./AccountFooter";
import { isNavigableCitation } from "./PdfViewer";
import ResourceActions from "./ResourceActions";
import { Button, ErrorState, IconButton, LoadingState } from "./ui";

export function WorkspacePanel({ desktop, open, onClose, id, title, side, children }) {
  const dialog = useRef(null);

  useEffect(() => {
    const element = dialog.current;
    if (!element) return;
    if (open && !element.open) element.showModal();
    if (!open && element.open) element.close();
  }, [open, desktop]);

  if (desktop) {
    return <aside id={id} className={`research-panel research-panel--${side} scroll-region`} aria-label={title}
      hidden={!open}>{children}</aside>;
  }

  return (
    <dialog ref={dialog} id={id} className={`research-drawer research-drawer--${side} scroll-region`}
      aria-label={title} onClose={onClose}>
      <div className="research-drawer-header">
        <strong>{title}</strong>
        <IconButton label={`Close ${title.toLowerCase()}`} onClick={() => dialog.current.close()}>×</IconButton>
      </div>
      {children}
    </dialog>
  );
}

export function ResearchNavigation({ collectionId, chat, onNewChat, onOpenChat, onChatAction }) {
  const { collection, documents, documentError, retryDocuments, readyCount, sessions,
    sessionId, sessionError, retrySessions, historyLoading, activity } = chat;
  const [openMenu, setOpenMenu] = useState(null);
  return (
    <div className="research-nav">
      <div className="research-nav-scroll scroll-region">
        <Link to="/" className="shell-brand" aria-label="InCite library">
          <span className="book-mark" aria-hidden="true" />
          <span className="shell-wordmark">InCite</span>
        </Link>

        <nav className="research-route-links" aria-label="Workspace destinations">
          <Link to="/">Back to library</Link>
        </nav>

        <div className="research-collection">
          <h2>{collection?.name ?? "Collection"}</h2>
          {documents && <p>{readyCount} {readyCount === 1 ? "document" : "documents"} ready</p>}
        </div>

        <section className="research-sidebar-section" aria-labelledby="research-history-heading">
          <div className="research-section-heading">
            <h3 id="research-history-heading">Chats</h3>
            <Button id="research-new-chat" className="library-primary" onClick={onNewChat} disabled={Boolean(activity)}>New chat</Button>
          </div>
          {sessionError && (
            <div className="research-panel-error">
              <ErrorState>Could not load chat history.</ErrorState>
              <Button onClick={retrySessions}>Retry chats</Button>
            </div>
          )}
          {!sessions && !sessionError && <LoadingState>Loading chats…</LoadingState>}
          {sessions?.length === 0 && !sessionError && <p className="research-muted">No previous chats.</p>}
          {sessions?.length > 0 && (
            <ul className="research-session-list">
              {sessions.map((session) => {
                const title = session.title || "Untitled chat";
                return (
                  <li key={session.id} className={session.id === sessionId ? "research-session-active" : undefined}>
                    <button type="button" className="research-session-title" title={title}
                      disabled={Boolean(activity)} aria-current={session.id === sessionId ? "true" : undefined}
                      onClick={() => onOpenChat(session.id)}
                    >{title}</button>
                    <ResourceActions label={`Actions for chat: ${title}`} className="research-session-actions"
                      open={openMenu === session.id} onOpenChange={(open) => setOpenMenu(open ? session.id : null)}
                      disabled={Boolean(activity) || historyLoading}
                      items={[
                        { text: "Rename chat", action: (trigger) => onChatAction(session, trigger, true) },
                        { text: "Delete chat", action: (trigger) => onChatAction(session, trigger, false), destructive: true },
                      ]} />
                  </li>
                );
              })}
            </ul>
          )}
        </section>

        <section className="research-sidebar-section" aria-labelledby="research-documents-heading">
          <div className="research-section-heading">
            <h3 id="research-documents-heading">Documents</h3>
          </div>
          {documentError && (
            <div className="research-panel-error">
              <ErrorState>Could not refresh documents.</ErrorState>
              <Button onClick={retryDocuments}>Retry documents</Button>
            </div>
          )}
          {!documents && !documentError && <LoadingState>Loading documents…</LoadingState>}
          {documents?.length === 0 && <p className="research-muted">No PDFs in this collection.</p>}
          {documents?.length > 0 && (
            <ul className="research-documents">
              {documents.map((item) => (
                <li key={item.id}>
                  <span className="research-document-name">{item.filename}</span>
                  <span className={`status-badge status-${item.status}`}>{item.status}</span>
                </li>
              ))}
            </ul>
          )}
          <Link className="ui-button" to={`/collections/${collectionId}`}>Manage documents</Link>
        </section>
      </div>
      <AccountFooter />
    </div>
  );
}

export function ResearchSources({ reply, replyNumber, onOpenPdf }) {
  const failed = reply?.confidence === "error";
  const citations = failed ? [] : reply?.citations ?? [];
  return (
    <section className="research-sources" aria-labelledby="research-sources-title">
      <header>
        <h2 id="research-sources-title">Sources</h2>
        {reply && <p className="research-source-reply">Assistant reply {replyNumber}</p>}
      </header>
      {failed ? (
        <div className="research-source-empty">
          <h3>No sources for this reply</h3>
          <p className="research-muted">Answer generation failed. Earlier replies still have their own sources where available.</p>
        </div>
      ) : citations.length === 0 ? (
        <p className="research-muted">{reply ? "No sources were attached to this reply." : "Sources appear here when an answer includes retrieved passages."}</p>
      ) : (
        <>
          <p className="research-muted">{citations.some(({ kind }) => kind === "figure")
            ? "Figure evidence from the original PDF." : "Retrieved passages associated with this reply."}</p>
          <ol className="research-source-list" role="list">
            {citations.map((citation, index) => (
              <li key={index}>
                <details className="research-source-card">
                  <summary>
                    <span className="research-source-number" aria-hidden="true">{String(index + 1).padStart(2, "0")}</span>
                    <span className="research-source-metadata">
                      <span className="research-source-name" title={citation.document_name}>{citation.document_name}</span>
                      <span className="research-source-page">
                        {citation.kind === "figure" ? "Figure on page " : "Page "}{citation.page_number}
                      </span>
                    </span>
                    <span className="research-source-chevron" aria-hidden="true" />
                  </summary>
                  {citation.excerpt ? <p>{citation.excerpt}</p>
                    : (citation.excerpt == null || !citation.kind) && <p className="research-muted">Excerpt unavailable.</p>}
                  {isNavigableCitation(citation) && (
                    <Button className="research-source-open" onClick={(event) => onOpenPdf(citation, event.currentTarget)}>
                      {`Open PDF at page ${citation.page_number}`}
                    </Button>
                  )}
                </details>
              </li>
            ))}
          </ol>
        </>
      )}
    </section>
  );
}
