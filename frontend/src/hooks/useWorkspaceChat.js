import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { useLocation, useSearchParams } from "react-router-dom";
import { api } from "../api/client";

const STATUS_REFRESH_MS = 3000;
const SESSION_ID = /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i;
const EMPTY_MESSAGES = [];
const SESSION_UNAVAILABLE = "This chat is unavailable in this collection.";

function latestSavedSource(messages) {
  let latestReply = -1;
  for (let index = messages.length - 1; index >= 0; index -= 1) {
    if (messages[index].role !== "assistant") continue;
    if (messages[index].citations?.length) return index;
    if (latestReply === -1) latestReply = index;
  }
  return latestReply;
}

export default function useWorkspaceChat(token, collectionId) {
  const [searchParams, setSearchParams] = useSearchParams();
  const sessionId = searchParams.get("session")?.toLowerCase() ?? null;
  const { key: locationKey } = useLocation();
  const [collection, setCollection] = useState(null);
  const [collectionError, setCollectionError] = useState(null);
  const [documents, setDocuments] = useState(null);
  const [documentError, setDocumentError] = useState(null);
  const [documentRefresh, setDocumentRefresh] = useState(0);
  const [sessions, setSessions] = useState(null);
  const [sessionError, setSessionError] = useState(null);
  const [sessionRefresh, setSessionRefresh] = useState(0);
  const [messages, setMessages] = useState([]);
  const [historyState, setHistoryState] = useState({ id: null, status: "ready" });
  const [historyRefresh, setHistoryRefresh] = useState(0);
  const [sourceIndex, setSourceIndex] = useState(-1);
  const [draft, setDraft] = useState("");
  const [activity, setActivity] = useState(null);
  const [messageError, setMessageError] = useState(null);
  const lifetime = useRef(null);
  const mutation = useRef(false);
  const createdSession = useRef(null);
  const activeLocation = useRef(locationKey);

  useLayoutEffect(() => {
    activeLocation.current = locationKey;
  }, [locationKey]);

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    lifetime.current = controller;
    api.getCollection(token, collectionId, signal).then((result) => {
      if (!signal.aborted) setCollection(result);
    }).catch((error) => {
      if (!signal.aborted) setCollectionError(error.message);
    });
    return () => controller.abort();
  }, [token, collectionId]);

  useEffect(() => {
    const controller = new AbortController();
    let timer;
    async function refresh() {
      try {
        const result = await api.listDocuments(token, collectionId, controller.signal);
        if (controller.signal.aborted) return;
        setDocuments(result);
        if (result.some((item) => item.status === "processing")) {
          timer = setTimeout(refresh, STATUS_REFRESH_MS);
        }
      } catch (error) {
        if (!controller.signal.aborted) setDocumentError(error.message);
      }
    }
    void refresh();
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [token, collectionId, documentRefresh]);

  useEffect(() => {
    const controller = new AbortController();
    Promise.resolve().then(() => {
      if (!controller.signal.aborted) return api.listSessions(token, controller.signal);
    }).then((result) => {
      if (controller.signal.aborted) return;
      const matches = result.filter((session) => session.collection_id === collectionId);
      setSessions((current) => [
        ...(current ?? []).filter((session) => !matches.some((item) => item.id === session.id)),
        ...matches,
      ]);
    }).catch((error) => {
      if (!controller.signal.aborted) setSessionError(error.message);
    });
    return () => controller.abort();
  }, [token, collectionId, sessionRefresh]);

  function retryDocuments() {
    setDocumentError(null);
    setDocumentRefresh((value) => value + 1);
  }

  function retrySessions() {
    setSessionError(null);
    setSessionRefresh((value) => value + 1);
  }

  const clearConversation = useCallback(() => {
    setMessages([]);
    setSourceIndex(-1);
    setDraft("");
    setMessageError(null);
  }, []);

  const sessionsLoaded = sessions !== null;
  const sessionIsOwnedHere = Boolean(sessions?.some((session) => session.id === sessionId));
  const access = sessionId === null ? "new"
    : !SESSION_ID.test(sessionId) ? "unavailable"
    : sessionIsOwnedHere ? "allowed"
    : sessionsLoaded ? "unavailable"
    : sessionError ? "error" : "checking";

  useEffect(() => {
    if (sessionId !== null && createdSession.current === sessionId) {
      createdSession.current = null;
      return;
    }

    clearConversation();
    if (access === "new") {
      setHistoryState({ id: null, status: "ready" });
      return;
    }
    if (access === "unavailable") {
      setHistoryState({ id: sessionId, status: "unavailable", error: SESSION_UNAVAILABLE });
      return;
    }
    if (access !== "allowed") {
      setHistoryState(access === "error"
        ? { id: sessionId, status: "error", error: "Could not verify this chat." }
        : { id: sessionId, status: "loading" });
      return;
    }

    setHistoryState({ id: sessionId, status: "loading" });
    const controller = new AbortController();
    const { signal } = controller;
    Promise.resolve().then(() => {
      if (!signal.aborted) return api.getSessionMessages(token, sessionId, signal);
    }).then((result) => {
      if (signal.aborted) return;
      setMessages(result);
      setSourceIndex(latestSavedSource(result));
      setHistoryState({ id: sessionId, status: "ready" });
    }).catch((error) => {
      if (signal.aborted) return;
      setHistoryState(error.status === 404 || error.status === 403
        ? { id: sessionId, status: "unavailable", error: SESSION_UNAVAILABLE }
        : { id: sessionId, status: "error", error: error.message });
    });
    return () => controller.abort();
  }, [sessionId, access, historyRefresh, clearConversation, token]);

  const currentHistory = historyState.id === sessionId;
  const historyLoading = !currentHistory || historyState.status === "loading";
  const historyError = currentHistory ? historyState.error : null;
  const historyUnavailable = currentHistory && historyState.status === "unavailable";

  function selectSession(id, replace = false) {
    const next = new URLSearchParams(searchParams);
    if (id === null) next.delete("session");
    else next.set("session", id);
    setSearchParams(next, { replace });
  }

  function startNew() {
    if (mutation.current) return false;
    if (sessionId !== null) selectSession(null);
    else clearConversation();
    return true;
  }

  function openSession(id) {
    if (!mutation.current && id !== sessionId) selectSession(id);
  }

  function retryHistory() {
    if (sessionError && !sessionsLoaded) retrySessions();
    else setHistoryRefresh((value) => value + 1);
  }

  async function mutateSession(id, title) {
    if (mutation.current || historyLoading) throw new Error("Wait for the current chat action to finish.");
    const { signal } = lifetime.current;
    mutation.current = true;
    const renaming = title !== undefined;
    setActivity(renaming ? "renaming" : "deleting");
    if (!renaming) setMessageError(null);
    try {
      const updated = renaming
        ? await api.renameSession(token, id, title, signal)
        : await api.deleteSession(token, id, signal);
      if (signal.aborted) return;
      if (renaming) {
        setSessions((current) => (current ?? []).map((session) => session.id === updated.id ? updated : session));
      } else {
        setSessions((current) => (current ?? []).filter((session) => session.id !== id));
        if (id === sessionId && activeLocation.current === locationKey) selectSession(null, true);
      }
    } finally {
      mutation.current = false;
      if (!signal.aborted) setActivity(null);
    }
  }

  const readyCount = documents?.filter((item) => item.status === "ready").length ?? 0;
  const canSend = Boolean(collection && readyCount && !activity && !historyLoading && !historyError);

  async function send(text, visual) {
    if (!text || !canSend || mutation.current) return;
    const { signal } = lifetime.current;
    mutation.current = true;
    setActivity("sending");
    setMessageError(null);
    setDraft("");
    setMessages((current) => [...current, { role: "user", content: text }]);
    try {
      const response = await api.sendMessage(token, collectionId, text, sessionId, signal, visual);
      if (signal.aborted) return;
      if (sessionId === null) {
        const created = { id: response.session_id, title: text.slice(0, 60) };
        setSessions((current) => [created, ...(current ?? []).filter((session) => session.id !== created.id)]);
      }
      if (activeLocation.current !== locationKey) return;
      const failed = response.confidence === "error";
      setMessages((current) => [...current, {
        ...response,
        role: "assistant",
        content: response.message,
        citations: failed ? [] : response.citations,
        source_attribution_unavailable: response.source_attribution_unavailable,
      }]);
      if (!response.is_conversational && response.confidence !== "none") {
        setSourceIndex(messages.length + 1);
      }
      if (sessionId === null) {
        createdSession.current = response.session_id;
        setHistoryState({ id: response.session_id, status: "ready" });
        selectSession(response.session_id, true);
      }
    } catch (error) {
      if (signal.aborted || activeLocation.current !== locationKey) return;
      setDraft(text);
      setMessages((current) => current.slice(0, -1));
      const detail = error instanceof TypeError
        ? "Could not reach InCite. Check your connection and chat history before trying again."
        : error.status === 500 || error.status === undefined
          ? "Could not confirm your message was saved. Check chat history before trying again."
          : `Could not send your message. ${error.message}`;
      setMessageError(error.requestId ? `${detail} Request reference: ${error.requestId}` : detail);
    } finally {
      mutation.current = false;
      if (!signal.aborted) setActivity(null);
    }
  }

  return {
    collection, collectionError, documents, documentError, retryDocuments, readyCount,
    sessions, sessionError, retrySessions, sessionId, historyLoading, historyError, historyUnavailable, retryHistory, openSession,
    messages: currentHistory ? messages : EMPTY_MESSAGES,
    sourceIndex: currentHistory ? sourceIndex : -1, setSourceIndex, startNew, mutateSession,
    draft: currentHistory ? draft : "", setDraft, activity, messageError: currentHistory ? messageError : null, canSend, send,
  };
}
