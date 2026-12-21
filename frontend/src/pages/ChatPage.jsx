import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import useWorkspaceChat from "../hooks/useWorkspaceChat";
import useWorkspacePanels from "../hooks/useWorkspacePanels";
import CollectionDialog from "../components/CollectionDialog";
import { isNavigableCitation, PdfViewerDialog } from "../components/PdfViewer";
import { visualRegion } from "../components/pdfVisualRegion";
import { ResearchNavigation, ResearchSources, WorkspacePanel } from "../components/ResearchWorkspacePanels";
import ThemeControl from "../components/ThemeControl";
import WorkspaceMessage from "../components/WorkspaceMessage";
import WorkspaceResizeHandle from "../components/WorkspaceResizeHandle";
import { Button, ErrorState, IconButton, LoadingState } from "../components/ui";
import "../styles/research-workspace.css";

const DESKTOP_QUERY = "(min-width: 72rem)";
const PANEL_VISIBILITY_KEY = "incite_workspace_panel_visibility";
const STARTER_QUESTIONS = [
  "What are the main ideas in this collection?",
  "Which methods or approaches do the documents describe?",
  "What limitations do the authors mention?",
];

function readPanelVisibility() {
  try {
    return JSON.parse(localStorage.getItem(PANEL_VISIBILITY_KEY));
  } catch {
    return null;
  }
}

function EmptyConversation({ documents, readyCount, canSend, onSend }) {
  if (!documents) {
    return <div className="research-empty">
      <h2>Start with your documents</h2>
      <p>Once the document list is available, you can ask about ready PDFs.</p>
    </div>;
  }

  return (
    <div className="research-empty">
      <div className="research-empty-mark" aria-hidden="true"><span className="book-mark" /></div>
      <h2>{readyCount ? "What would you like to explore?" : "Start with a ready PDF"}</h2>
      <p>{readyCount
        ? "Ask a question about your documents and explore the passages that accompany the answer."
        : "Upload a PDF or wait for processing to finish. Existing chats are available in navigation."}</p>
      {readyCount > 0 && (
        <ul className="research-starters" aria-label="Starter questions">
          {STARTER_QUESTIONS.map((question) => (
            <li key={question}><Button onClick={() => onSend(question)} disabled={!canSend}>{question}</Button></li>
          ))}
        </ul>
      )}
    </div>
  );
}

function ResearchWorkspace({ collectionId, token }) {
  const chat = useWorkspaceChat(token, collectionId);
  const { collection, collectionError, documents, documentError, readyCount, sessionId,
    sessions, messages, historyLoading, historyError, activity, sourceIndex, setSourceIndex,
    draft, setDraft, canSend, messageError, send } = chat;
  const [desktop, setDesktop] = useState(() => window.matchMedia(DESKTOP_QUERY).matches);
  const [visibility, setVisibility] = useState(readPanelVisibility);
  const showNavigation = visibility?.navigation !== false;
  const showSources = visibility?.sources !== false;
  const [drawer, setDrawer] = useState(null);
  const [chatDialog, setChatDialog] = useState(null);
  const [pendingFollowUp, setPendingFollowUp] = useState(null);
  const [preview, setPreview] = useState(null);
  const [figureMode, setFigureMode] = useState(false);
  const [figureConsent, setFigureConsent] = useState(false);
  const [figureDocument, setFigureDocument] = useState("");
  const [figurePage, setFigurePage] = useState("");
  const drawerTrigger = useRef(null);
  const chatActionTrigger = useRef(null);
  const conversation = useRef(null);
  const composerInput = useRef(null);
  const pdfTrigger = useRef(null);
  const workspace = useRef(null);
  const panels = useWorkspacePanels(workspace, {
    navigationOpen: desktop && showNavigation,
    sourcesOpen: desktop && showSources,
  });

  useEffect(() => {
    setPreview(null);
    pdfTrigger.current = null;
    setFigureMode(false);
    setFigureConsent(false);
    setFigureDocument("");
    setFigurePage("");
  }, [token, sessionId]);

  useEffect(() => {
    try {
      localStorage.setItem(PANEL_VISIBILITY_KEY, JSON.stringify({ navigation: showNavigation, sources: showSources }));
    } catch {
      // The controls remain usable without local storage.
    }
  }, [showNavigation, showSources]);

  useEffect(() => {
    const media = window.matchMedia(DESKTOP_QUERY);
    function update(event) {
      setDrawer(null);
      setDesktop(event.matches);
    }
    media.addEventListener("change", update);
    return () => media.removeEventListener("change", update);
  }, []);

  useEffect(() => {
    const viewport = window.visualViewport;
    if (!viewport || desktop) return;
    const element = workspace.current;
    function resize() {
      if (viewport.scale === 1 && viewport.height < window.innerHeight - 1) {
        element.style.setProperty("--research-height", `${viewport.height}px`);
      } else {
        element.style.removeProperty("--research-height");
      }
    }
    resize();
    viewport.addEventListener("resize", resize);
    return () => {
      viewport.removeEventListener("resize", resize);
      element.style.removeProperty("--research-height");
    };
  }, [desktop]);

  useEffect(() => {
    document.title = collection ? `Chat · ${collection.name} · InCite` : "InCite";
  }, [collection]);

  useEffect(() => {
    const log = conversation.current;
    log.scrollTo({
      top: log.scrollHeight,
      behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth",
    });
  }, [messages, activity]);

  function openDrawer(side, trigger) {
    drawerTrigger.current = { side, trigger };
    setDrawer(side);
  }

  function closeDrawer(side, event) {
    if (event.currentTarget.open) return;
    if (side === "sources") setPreview(null);
    setDrawer((current) => current === side ? null : current);
    const opener = drawerTrigger.current;
    if (opener?.side === side) {
      drawerTrigger.current = null;
      if (opener.trigger.isConnected) opener.trigger.focus();
    }
  }

  function selectSources(index, event) {
    setPreview(null);
    setSourceIndex(index);
    if (desktop) setVisibility({ navigation: showNavigation, sources: true });
    else openDrawer("sources", event.currentTarget);
  }

  function openPdf(citation, trigger) {
    pdfTrigger.current = trigger;
    setPreview((current) => ({ citation, token, sessionId, navigation: (current?.navigation ?? 0) + 1 }));
  }

  function closePdf() {
    setPreview(null);
    pdfTrigger.current?.focus();
    pdfTrigger.current = null;
  }

  function chooseFollowUp(question) {
    if (!canSend || !question) return;
    if (draft.trim() && draft !== question) {
      setPendingFollowUp({ draft, question });
    } else {
      setPendingFollowUp(null);
      setDraft(question);
    }
    composerInput.current?.focus();
  }

  function resolveFollowUp(replace) {
    if (replace) setDraft(pendingFollowUp.question);
    setPendingFollowUp(null);
    composerInput.current?.focus();
  }

  const visualActive = figureMode && collection?.visual_qa_enabled === true;
  const readyDocuments = documents?.filter((document) => document.status === "ready") ?? [];
  const physicalPage = Number(figurePage);
  const pageChosen = Boolean(figureDocument) && readyDocuments.some(({ id }) => id === figureDocument)
    && Number.isSafeInteger(physicalPage) && physicalPage > 0;
  const visualSubmitAllowed = !visualActive || (figureConsent
    && (!figureDocument || pageChosen) && new TextEncoder().encode(draft.trim()).length <= 1000);

  function submitDraft() {
    if (!canSend || !draft.trim() || !visualSubmitAllowed) return;
    setPendingFollowUp(null);
    if (visualActive) {
      void send(draft.trim(), {
        consent: true,
        ...(pageChosen ? { page: { document_id: figureDocument, page_number: physicalPage } } : {}),
      });
      setFigureConsent(false);
    } else {
      void send(draft.trim());
    }
  }

  useLayoutEffect(() => {
    const trigger = chatActionTrigger.current;
    if (chatDialog || activity || !trigger) return;
    chatActionTrigger.current = null;
    const controls = [trigger, document.getElementById("research-new-chat"),
      document.getElementById("research-navigation-toggle")];
    controls.find((control) => control?.isConnected && !control.disabled && control.getClientRects().length)?.focus();
  }, [chatDialog, activity]);

  const navigationOpen = desktop ? showNavigation : drawer === "navigation";
  const sourcesOpen = desktop ? showSources : drawer === "sources";
  const activePreview = preview && preview.token === token && preview.sessionId === sessionId ? preview : null;
  const chatTitle = sessions?.find((session) => session.id === sessionId)?.title
    || (sessionId ? "Untitled chat" : "New chat");
  const sourceReply = messages[sourceIndex];
  const sourceReplyNumber = messages.slice(0, sourceIndex + 1).filter((message) => message.role === "assistant").length;
  let replies = 0;

  return (
    <div ref={workspace} className="research-workspace" data-desktop={desktop}
      data-navigation={desktop && navigationOpen} data-sources={desktop && sourcesOpen}
      data-dragging={panels.dragging || undefined}
      style={{ "--research-navigation-width": `${panels.navigation}px`, "--research-sources-width": `${panels.sources}px` }}>
      <WorkspacePanel desktop={desktop} open={navigationOpen} onClose={(event) => closeDrawer("navigation", event)}
        id="research-navigation" side="navigation" title="Workspace navigation">
        <ResearchNavigation collectionId={collectionId} chat={chat} onNewChat={() => {
          if (chat.startNew() && !desktop) setDrawer(null);
        }} onOpenChat={(id) => {
          chat.openSession(id);
          if (!desktop) setDrawer(null);
        }} onChatAction={(session, trigger, rename) => {
          chatActionTrigger.current = trigger;
          setChatDialog({ session, rename });
        }} />
      </WorkspacePanel>
      {desktop && navigationOpen && (
        <WorkspaceResizeHandle side="navigation" controls="research-navigation" {...panels.handleProps("navigation")} />
      )}

      <section id="research-conversation" className="research-conversation"
        aria-labelledby="research-conversation-title" tabIndex={-1}>
        <header className="research-conversation-header">
          <IconButton id="research-navigation-toggle" aria-expanded={navigationOpen} aria-controls="research-navigation"
            aria-haspopup={desktop ? undefined : "dialog"}
            label={desktop && navigationOpen ? "Collapse workspace navigation" : "Open workspace navigation"}
            onClick={(event) => desktop
              ? setVisibility({ navigation: !showNavigation, sources: showSources })
              : openDrawer("navigation", event.currentTarget)}>
            <span className="sidebar-toggle-icon" />
          </IconButton>
          <div className="research-conversation-heading">
            <p>{collection?.name ?? "Workspace"}</p>
            <h1 id="research-conversation-title">{chatTitle}</h1>
          </div>
          <div className="research-header-actions">
            <IconButton id="research-sources-toggle" aria-expanded={sourcesOpen} aria-controls="research-sources"
              aria-haspopup={desktop ? undefined : "dialog"}
              label={desktop && sourcesOpen ? "Collapse sources" : "Open sources"}
              onClick={(event) => {
                if (!desktop) openDrawer("sources", event.currentTarget);
                else {
                  if (showSources) setPreview(null);
                  setVisibility({ navigation: showNavigation, sources: !showSources });
                }
              }}>
              <span className="sidebar-toggle-icon sidebar-toggle-icon--right" />
            </IconButton>
            <ThemeControl />
          </div>
        </header>

        <div className="research-conversation-scroll scroll-region" ref={conversation}>
          <div className="research-thread" role="log" aria-label="Conversation messages">
            {collectionError ? <ErrorState>Could not open this collection. {collectionError}</ErrorState>
              : !collection ? <LoadingState>Loading workspace…</LoadingState> : null}
            {historyLoading && <LoadingState>Loading conversation…</LoadingState>}
            {historyError && (
              <div className="research-history-error">
                <ErrorState>Could not load this conversation. {historyError}</ErrorState>
                {chat.historyUnavailable
                  ? <Button onClick={chat.startNew}>Start a new chat</Button>
                  : <Button onClick={chat.retryHistory}>Retry conversation</Button>}
              </div>
            )}
            {collection && !historyLoading && !historyError && messages.length === 0 && (
              <EmptyConversation documents={documents} readyCount={readyCount} canSend={canSend} onSend={send} />
            )}
            {messages.map((message, index) => (
              <WorkspaceMessage key={message.id ?? index} message={message}
                replyNumber={message.role === "assistant" ? ++replies : undefined}
                selected={sourceIndex === index}
                onShowSources={(event) => selectSources(index, event)}
                onChooseFollowUp={chooseFollowUp} canSend={canSend}
              />
            ))}
            {activity === "sending" && <LoadingState>Preparing an answer…</LoadingState>}
          </div>
        </div>

        <footer className="research-composer">
          {messageError && <ErrorState>{messageError}</ErrorState>}
          {collection && documentError ? (
            <p className="research-composer-note">Document status could not be refreshed. <Button onClick={chat.retryDocuments}>Retry</Button></p>
          ) : collection && documents && readyCount === 0 && (
            <p className="research-composer-note">A ready PDF is needed to send a message. <Link to={`/collections/${collectionId}`}>Manage documents</Link></p>
          )}
          {pendingFollowUp && pendingFollowUp.draft === draft && canSend && (
            <div className="research-draft-choice">
              <p role="status">Replace your draft with the suggested question?</p>
              <div>
                <Button onClick={() => resolveFollowUp(false)}>Keep draft</Button>
                <Button onClick={() => resolveFollowUp(true)}>Replace draft</Button>
              </div>
            </div>
          )}
          {collection?.visual_qa_enabled && (
            <div className="research-figure-controls">
              <label>
                <input type="checkbox" checked={visualActive} disabled={Boolean(activity)}
                  onChange={(event) => {
                    setFigureMode(event.target.checked);
                    setFigureConsent(false);
                  }} />
                Ask about figures
              </label>
              {visualActive && <>
                <div className="research-figure-page">
                  <label>Figure PDF
                    <select value={figureDocument} disabled={Boolean(activity)} onChange={(event) => {
                      setFigureDocument(event.target.value);
                      setFigurePage("");
                      setFigureConsent(false);
                    }}>
                      <option value="">Find automatically</option>
                      {readyDocuments.map(({ id, filename }) => <option key={id} value={id}>{filename}</option>)}
                    </select>
                  </label>
                  {figureDocument && <label>Physical page
                    <input type="number" min="1" step="1" value={figurePage}
                      disabled={Boolean(activity)} onChange={(event) => {
                        setFigurePage(event.target.value);
                        setFigureConsent(false);
                      }} />
                  </label>}
                </div>
                <p className="research-composer-note">Automatic search looks across this collection. Choose a PDF and physical page if it misses a figure.</p>
                {new TextEncoder().encode(draft.trim()).length > 1000 &&
                  <p className="research-composer-note" role="status">Shorten the visual question to 1,000 UTF-8 bytes.</p>}
                <label>
                  <input type="checkbox" checked={figureConsent} disabled={Boolean(activity)}
                    onChange={(event) => setFigureConsent(event.target.checked)} />
                  Send my question, up to two figure crops, and relevant PDF passages, captions and filenames to Groq for this message.
                </label>
              </>}
            </div>
          )}
          <form className="research-composer-form" aria-busy={activity === "sending"} onSubmit={(event) => {
            event.preventDefault();
            submitDraft();
          }}>
            <textarea ref={composerInput} rows={2} aria-label="Question for this collection"
              placeholder="Ask about this collection…" value={draft} disabled={!canSend}
              onChange={(event) => {
                setPendingFollowUp(null);
                setDraft(event.target.value);
              }}
              onKeyDown={(event) => {
                if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
                  event.preventDefault();
                  submitDraft();
                }
              }}
            />
            <Button className="library-primary research-send" type="submit"
              aria-label={activity === "sending" ? "Sending message" : "Send message"}
              title={activity === "sending" ? "Sending message" : "Send message"} disabled={!canSend || !draft.trim() || !visualSubmitAllowed}>
              {activity === "sending" ? <span className="research-send-progress" aria-hidden="true">…</span> : (
                <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"
                  strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                  <path d="M12 19V5m-6 6 6-6 6 6" />
                </svg>
              )}
            </Button>
          </form>
        </footer>
      </section>

      {desktop && sourcesOpen && (
        <WorkspaceResizeHandle side="sources" controls="research-sources" {...panels.handleProps("sources")} />
      )}
      <WorkspacePanel desktop={desktop} open={sourcesOpen} onClose={(event) => closeDrawer("sources", event)}
        id="research-sources" side="sources" title="Sources">
        <ResearchSources key={sourceIndex} reply={sourceReply} replyNumber={sourceReplyNumber} onOpenPdf={openPdf} />
      </WorkspacePanel>
      {activePreview && <PdfViewerDialog key={activePreview.citation.document_id}
        token={token} documentId={activePreview.citation.document_id}
        filename={activePreview.citation.document_name} citation={activePreview.citation}
        figureCitations={[...new Map((sourceReply?.citations ?? [])
          .filter((citation) => citation.document_id === activePreview.citation.document_id
            && isNavigableCitation(citation) && visualRegion(citation))
          .map((citation) => [citation.visual_region.visual_id, citation])).values()]}
        navigation={activePreview.navigation} onClose={closePdf}
        citationPages={[...new Set((sourceReply?.citations ?? [])
          .filter((citation) => citation.document_id === activePreview.citation.document_id && isNavigableCitation(citation))
          .map((citation) => citation.page_number))]} />}
      {chatDialog && (
        <CollectionDialog chatSession={chatDialog.session} rename={chatDialog.rename}
          onSubmit={(title) => chat.mutateSession(chatDialog.session.id, chatDialog.rename ? title : undefined)}
          onClose={() => setChatDialog(null)} />
      )}
    </div>
  );
}

export default function ChatPage() {
  const { collectionId } = useParams();
  const { token } = useAuth();
  return <ResearchWorkspace key={collectionId} collectionId={collectionId} token={token} />;
}
