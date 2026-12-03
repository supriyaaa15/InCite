import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import { useAuth } from "../context/AuthContext";
import { EmptyState, ErrorState, LoadingState, PageHeader } from "../components/ui";

export default function CollectionsPage() {
  const { token } = useAuth();

  const [collections, setCollections] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  const [showForm, setShowForm] = useState(false);
  const [newName, setNewName] = useState("");
  const [creating, setCreating] = useState(false);
  const [createError, setCreateError] = useState(null);
  const [deletingId, setDeletingId] = useState(null);

  useEffect(() => {
    document.title = "Collections · InCite";
  }, []);

  useEffect(() => {
    api
      .listCollections(token)
      .then(setCollections)
      .catch((err) => setError(err.message))
      .finally(() => setLoading(false));
  }, [token]);

  async function handleCreate(e) {
    e.preventDefault();
    if (!newName.trim()) return;
    setCreating(true);
    setCreateError(null);
    try {
      const collection = await api.createCollection(token, newName.trim());
      setCollections((prev) => [collection, ...prev]);
      setNewName("");
      setShowForm(false);
    } catch (err) {
      setCreateError(err.message);
    } finally {
      setCreating(false);
    }
  }

  async function handleDelete(collectionId, name) {
    const confirmed = window.confirm(
      `Request deletion of "${name}"? It will disappear from your active collections. Files and stored chunks remain pending cleanup. Existing chats are retained.`,
    );
    if (!confirmed) return;

    setDeletingId(collectionId);
    try {
      await api.deleteCollection(token, collectionId);
      setCollections((prev) => prev.filter((c) => c.id !== collectionId));
    } catch (err) {
      setError(err.message);
    } finally {
      setDeletingId(null);
    }
  }

  return (
    <>
      <PageHeader title="Research library">
        <button className="btn-primary btn-compact" onClick={() => setShowForm((v) => !v)}>
          {showForm ? "Cancel" : "+ New collection"}
        </button>
      </PageHeader>

      {showForm && (
        <form className="inline-form" onSubmit={handleCreate}>
          {createError && <ErrorState>{createError}</ErrorState>}
          <input
            type="text"
            aria-label="Collection name"
            placeholder="e.g. College Notes, Resume, Research Papers"
            value={newName}
            onChange={(e) => setNewName(e.target.value)}
            autoFocus
          />
          <button className="btn-primary btn-compact" type="submit" disabled={creating}>
            {creating ? "Creating..." : "Create"}
          </button>
        </form>
      )}

      {loading && <LoadingState>Loading collections...</LoadingState>}
      {error && <ErrorState>{error}</ErrorState>}

      {!loading && !error && collections.length === 0 && (
        <EmptyState>No collections yet. Create one to start adding PDFs.</EmptyState>
      )}

      <div className="collection-grid">
        {collections.map((c) => (
          <article key={c.id} className="collection-card">
            <div className="collection-card-top">
              <h3><Link className="collection-card-link" to={`/collections/${c.id}`}>{c.name}</Link></h3>
              <button
                className="btn-icon-delete"
                onClick={() => handleDelete(c.id, c.name)}
                disabled={deletingId === c.id}
                title="Delete collection"
                aria-label={`Delete ${c.name}`}
              >
                {deletingId === c.id ? "..." : "×"}
              </button>
            </div>
            <span className="mono muted-small">
              {new Date(c.created_at).toLocaleDateString()}
            </span>
          </article>
        ))}
      </div>
    </>
  );
}
