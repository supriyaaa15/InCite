import { useEffect, useRef, useState } from "react";
import { api } from "../api/client";

export default function useCollectionLibrary(token) {
  const [collections, setCollections] = useState([]);
  const [status, setStatus] = useState("loading");
  const [error, setError] = useState(null);
  const [revision, setRevision] = useState(0);
  const request = useRef(null);

  useEffect(() => {
    // The shell owns the list. Reuse a pending request across Strict Mode's effect replay.
    if (request.current?.token !== token || request.current?.revision !== revision) {
      request.current = { token, revision, promise: api.listCollections(token) };
    }

    let active = true;
    request.current.promise.then((items) => {
      if (!active) return;
      setCollections(items);
      setStatus("ready");
    }, (failure) => {
      if (!active) return;
      setError(failure.message);
      setStatus("error");
    });
    return () => { active = false; };
  }, [revision, token]);

  function retry() {
    setError(null);
    setStatus("loading");
    setRevision((previous) => previous + 1);
  }

  async function create(name) {
    const created = await api.createCollection(token, name);
    setCollections((previous) => [created, ...previous.filter((item) => item.id !== created.id)]);
    return created;
  }

  async function remove(id) {
    const result = await api.deleteCollection(token, id);
    setCollections((previous) => previous.filter((item) => item.id !== id));
    return result;
  }

  async function rename(id, name) {
    const updated = await api.renameCollection(token, id, name);
    setCollections((previous) => previous.map((item) => item.id === updated.id ? updated : item));
  }

  return { collections, status, error, retry, create, remove, rename };
}
