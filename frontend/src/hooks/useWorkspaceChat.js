import { useEffect, useRef, useState } from "react";
import { api } from "../api/client";

const STATUS_REFRESH_MS = 3000;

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
  const [collection, setCollection] = useState(null);
  const [collectionError, setCollectionError] = useState(null);
  const [documents, setDocuments] = useState(null);
  const [documentError, setDocumentError] = useState(null);
  const [documentRefresh, setDocumentRefresh] = useState(0);
  const [sessions, setSessions] = useState(null);
  const [sessionError, setSessionError] = useState(null);
  const [sessionRefresh, setSessionRefresh] = useState(0);
  const [sessionId, setSessionId] = useState(null);
  const [messages, setMessages] = useState([]);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [historyError, setHistoryError] = useState(null);
  const [sourceIndex, setSourceIndex] = useState(-1);
  const [draft, setDraft] = useState("");
  const [activity, setActivity] = useState(null);
  const [messageError, setMessageError] = useState(null);
  const lifetime = useRef(null);
  const history = useRef(null);
  const mutation = useRef(false);

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    lifetime.current = controller;
    api.getCollection(token, collectionId, signal).then((result) => {
      if (!signal.aborted) setCollection(result);
    }).catch((error) => {
      if (!signal.aborted) setCollectionError(error.message);
    });
    return () => {
      controller.abort();
      history.current?.abort();
    };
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
    api.listSessions(token, controller.signal).then((result) => {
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

  function resetConversation(id = null) {
    history.current?.abort();
    setSessionId(id);
    setMessages([]);
    setSourceIndex(-1);
    setDraft("");
    setHistoryError(null);
    setMessageError(null);
  }

  function startNew() {
    if (mutation.current) return false;
    resetConversation();
    setHistoryLoading(false);
    return true;
  }

  async function openSession(id) {
    if (mutation.current) return;
    resetConversation(id);
    setHistoryLoading(true);
    const controller = new AbortController();
    history.current = controller;
    try {
      const result = await api.getSessionMessages(token, id, controller.signal);
      if (controller.signal.aborted) return;
      setMessages(result);
      setSourceIndex(latestSavedSource(result));
    } catch (error) {
      if (!controller.signal.aborted) setHistoryError(error.message);
    } finally {
      if (!controller.signal.aborted) setHistoryLoading(false);
    }
  }

  async function deleteSession(id) {
    if (mutation.current || historyLoading) return;
    if (!window.confirm("Delete this chat? This cannot be undone.")) return;
    const { signal } = lifetime.current;
    mutation.current = true;
    setActivity("deleting");
    setMessageError(null);
    try {
      await api.deleteSession(token, id, signal);
      if (signal.aborted) return;
      setSessions((current) => (current ?? []).filter((session) => session.id !== id));
      if (id === sessionId) resetConversation();
    } catch (error) {
      if (!signal.aborted) setMessageError(`Could not delete this chat. ${error.message}`);
    } finally {
      mutation.current = false;
      if (!signal.aborted) setActivity(null);
    }
  }

  const readyCount = documents?.filter((item) => item.status === "ready").length ?? 0;
  const canSend = Boolean(collection && readyCount && !activity && !historyLoading && !historyError);

  async function send(text) {
    if (!text || !canSend || mutation.current) return;
    const { signal } = lifetime.current;
    mutation.current = true;
    setActivity("sending");
    setMessageError(null);
    setDraft("");
    setMessages((current) => [...current, { role: "user", content: text }]);
    try {
      const response = await api.sendMessage(token, collectionId, text, sessionId, signal);
      if (signal.aborted) return;
      const failed = response.confidence === "error";
      setMessages((current) => [...current, {
        ...response,
        role: "assistant",
        content: response.message,
        citations: failed ? [] : response.citations,
      }]);
      setSessionId(response.session_id);
      if (response.confidence !== "none") setSourceIndex(messages.length + 1);
      if (!sessionId) {
        const created = { id: response.session_id, title: text.slice(0, 60) };
        setSessions((current) => [created, ...(current ?? []).filter((session) => session.id !== created.id)]);
      }
    } catch (error) {
      if (signal.aborted) return;
      setDraft(text);
      setMessages((current) => current.slice(0, -1));
      setMessageError(error instanceof TypeError
        ? "Could not reach InCite. Check your connection and chat history before trying again."
        : `Could not send your message. ${error.message}`);
    } finally {
      mutation.current = false;
      if (!signal.aborted) setActivity(null);
    }
  }

  return {
    collection, collectionError, documents, documentError, retryDocuments, readyCount,
    sessions, sessionError, retrySessions, sessionId, historyLoading, historyError, openSession,
    messages, sourceIndex, setSourceIndex, startNew, deleteSession,
    draft, setDraft, activity, messageError, canSend, send,
  };
}
