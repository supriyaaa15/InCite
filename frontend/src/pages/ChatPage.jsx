import { useEffect, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import useWorkspaceChat from "../hooks/useWorkspaceChat";
import { ResearchNavigation, ResearchSources, WorkspacePanel } from "../components/ResearchWorkspacePanels";
import WorkspaceMessage from "../components/WorkspaceMessage";
import { Button, ErrorState, LoadingState } from "../components/ui";
import "../styles/research-workspace.css";

const DESKTOP_QUERY = "(min-width: 72rem)";
const STARTER_QUESTIONS = [
  "What are the main ideas in this collection?",
  "Which methods or approaches do the documents describe?",
  "What limitations do the authors mention?",
];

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
      <h2>{readyCount ? "What are you researching?" : "Start with a ready PDF"}</h2>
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
  const [showNavigation, setShowNavigation] = useState(true);
  const [showSources, setShowSources] = useState(true);
  const [drawer, setDrawer] = useState(null);
  const drawerTrigger = useRef(null);
  const conversation = useRef(null);
  const workspace = useRef(null);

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
    drawerTrigger.current = trigger;
    setDrawer(side);
  }

  function closeDrawer() {
    setDrawer(null);
    if (drawerTrigger.current?.isConnected) drawerTrigger.current.focus();
    drawerTrigger.current = null;
  }

  function selectSources(index, event) {
    setSourceIndex(index);
    if (desktop) setShowSources(true);
    else openDrawer("sources", event.currentTarget);
  }

  const navigationOpen = desktop ? showNavigation : drawer === "navigation";
  const sourcesOpen = desktop ? showSources : drawer === "sources";
  const chatTitle = sessions?.find((session) => session.id === sessionId)?.title
    || (sessionId ? "Untitled chat" : "New chat");
  const sourceReply = messages[sourceIndex];
  const sourceReplyNumber = messages.slice(0, sourceIndex + 1).filter((message) => message.role === "assistant").length;
  let replies = 0;

  return (
    <div ref={workspace} className="research-workspace" data-desktop={desktop}
      data-navigation={desktop && navigationOpen} data-sources={desktop && sourcesOpen}>
      <WorkspacePanel desktop={desktop} open={navigationOpen} onClose={closeDrawer}
        id="research-navigation" side="navigation" title="Research navigation">
        <ResearchNavigation collectionId={collectionId} chat={chat} onNewChat={() => {
          if (chat.startNew() && !desktop) setDrawer(null);
        }} onOpenChat={(id) => {
          void chat.openSession(id);
          if (!desktop) setDrawer(null);
        }} />
      </WorkspacePanel>

      <section id="research-conversation" className="research-conversation"
        aria-labelledby="research-conversation-title" tabIndex={-1}>
        <header className="research-conversation-header">
          <Button className="research-panel-toggle" aria-expanded={navigationOpen} aria-controls="research-navigation"
            aria-haspopup={desktop ? undefined : "dialog"}
            aria-label={desktop && navigationOpen ? "Collapse research navigation" : "Open research navigation"}
            onClick={(event) => desktop ? setShowNavigation((current) => !current) : openDrawer("navigation", event.currentTarget)}>
            <span className="sidebar-toggle-icon" aria-hidden="true" />
            <span>Navigation</span>
          </Button>
          <div className="research-conversation-heading">
            <p>{collection?.name ?? "Research workspace"}</p>
            <h1 id="research-conversation-title">{chatTitle}</h1>
          </div>
          <Button className="research-panel-toggle" aria-expanded={sourcesOpen} aria-controls="research-sources"
            aria-haspopup={desktop ? undefined : "dialog"}
            aria-label={desktop && sourcesOpen ? "Collapse sources" : "Open sources"}
            onClick={(event) => desktop ? setShowSources((current) => !current) : openDrawer("sources", event.currentTarget)}>
            Sources
          </Button>
        </header>

        <div className="research-conversation-scroll" ref={conversation}>
          <div className="research-thread" role="log" aria-label="Conversation messages">
            {collectionError ? <ErrorState>Could not open this collection. {collectionError}</ErrorState>
              : !collection ? <LoadingState>Loading workspace…</LoadingState> : null}
            {historyLoading && <LoadingState>Loading conversation…</LoadingState>}
            {historyError && (
              <div className="research-history-error">
                <ErrorState>Could not load this conversation. {historyError}</ErrorState>
                <Button onClick={() => chat.openSession(sessionId)}>Retry conversation</Button>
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
                onSend={send} canSend={canSend}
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
          <form className="research-composer-form" aria-busy={activity === "sending"} onSubmit={(event) => {
            event.preventDefault();
            void send(draft.trim());
          }}>
            <textarea rows={2} aria-label="Question for this collection"
              placeholder="Ask about this collection…" value={draft} disabled={!canSend}
              onChange={(event) => setDraft(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
                  event.preventDefault();
                  void send(draft.trim());
                }
              }}
            />
            <Button className="library-primary research-send" type="submit"
              aria-label={activity === "sending" ? "Sending message" : "Send message"}
              title={activity === "sending" ? "Sending message" : "Send message"} disabled={!canSend || !draft.trim()}>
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

      <WorkspacePanel desktop={desktop} open={sourcesOpen} onClose={closeDrawer}
        id="research-sources" side="sources" title="Sources">
        <ResearchSources key={sourceIndex} reply={sourceReply} replyNumber={sourceReplyNumber} />
      </WorkspacePanel>
    </div>
  );
}

export default function ChatPage() {
  const { collectionId } = useParams();
  const { token } = useAuth();
  return <ResearchWorkspace key={collectionId} collectionId={collectionId} token={token} />;
}
