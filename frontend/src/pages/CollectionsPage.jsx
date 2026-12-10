import { useEffect, useRef, useState } from "react";
import { useOutletContext } from "react-router-dom";
import CollectionCard, { CollectionIcon } from "../components/CollectionCard";
import CollectionDialog from "../components/CollectionDialog";
import { Button, ErrorState, LoadingState } from "../components/ui";
import "../styles/library.css";

const names = new Intl.Collator(undefined, { sensitivity: "base", numeric: true });
const byDate = (left, right) => new Date(left.created_at) - new Date(right.created_at);
const sorters = {
  newest: (left, right) => byDate(right, left),
  oldest: byDate,
  nameAsc: (left, right) => names.compare(left.name, right.name),
  nameDesc: (left, right) => names.compare(right.name, left.name),
};

export default function CollectionsPage() {
  const { collections, status, error, retry, create, remove, rename } = useOutletContext();
  const [search, setSearch] = useState("");
  const [sort, setSort] = useState("newest");
  const [openMenu, setOpenMenu] = useState(null);
  const [dialog, setDialog] = useState(null);
  const [message, setMessage] = useState(null);
  const restoreTarget = useRef(null);
  const primaryAction = useRef(null);
  const searchInput = useRef(null);
  const pageHeading = useRef(null);

  useEffect(() => { document.title = "Library | InCite"; }, []);

  const query = search.trim().toLocaleLowerCase();
  const matches = collections
    .filter((collection) => collection.name.toLocaleLowerCase().includes(query))
    .sort(sorters[sort]);

  function openDialog(collection, trigger, renaming = false) {
    restoreTarget.current = trigger;
    setOpenMenu(null);
    setMessage(null);
    setDialog({ collection, renaming });
  }

  function closeDialog() {
    const trigger = restoreTarget.current;
    setDialog(null);
    requestAnimationFrame(() => {
      if (trigger?.isConnected) trigger.focus();
      else (primaryAction.current || pageHeading.current)?.focus();
    });
  }

  async function submitDialog(name) {
    if (dialog.renaming) {
      await rename(dialog.collection.id, name);
      setMessage("Collection renamed.");
    } else if (dialog.collection) {
      const result = await remove(dialog.collection.id);
      setMessage(result?.status === "cleanup_pending"
        ? "Collection removed from your library. File cleanup is pending."
        : "Collection removed from your library.");
    } else {
      await create(name);
      // A name filter may otherwise hide the collection just created.
      setSearch("");
      setMessage("Collection created.");
    }
  }

  return (
    <div className="library-page">
      <header className="library-heading">
        <div>
          <h1 ref={pageHeading} tabIndex={-1}>Your library.</h1>
          <p>Organize your PDFs, ask questions, and explore your documents.</p>
        </div>
        {status === "ready" && collections.length > 0 && (
          <button ref={primaryAction} type="button" className="ui-button library-primary"
            onClick={(event) => openDialog(null, event.currentTarget)}>
            <span aria-hidden="true">+</span> New collection
          </button>
        )}
      </header>

      <div className="library-feedback" role="status">{message}</div>

      {status === "loading" && (
        <div className="library-state"><LoadingState>Loading collections...</LoadingState></div>
      )}

      {status === "error" && (
        <section className="library-state">
          <ErrorState>Could not load your library. {error}</ErrorState>
          <Button onClick={retry}>Try again</Button>
        </section>
      )}

      {status === "ready" && (
        <section className="library-collections" aria-labelledby="library-collection-count">
          <header className="library-list-header">
            <h2 id="library-collection-count">
              {collections.length} {collections.length === 1 ? "collection" : "collections"}
            </h2>
            {collections.length > 0 && (
              <div className="library-tools">
                <div className="library-search-field">
                  <label className="library-visually-hidden" htmlFor="library-search">Search collections</label>
                  <input id="library-search" ref={searchInput} type="search" value={search}
                    placeholder="Search collections" onChange={(event) => setSearch(event.target.value)} />
                </div>
                <div className="library-sort-field">
                  <label htmlFor="library-sort">Sort by</label>
                  <select id="library-sort" value={sort} onChange={(event) => setSort(event.target.value)}>
                    <option value="newest">Newest created</option>
                    <option value="oldest">Oldest created</option>
                    <option value="nameAsc">Name A–Z</option>
                    <option value="nameDesc">Name Z–A</option>
                  </select>
                </div>
              </div>
            )}
          </header>

          {collections.length === 0 ? (
            <div className="library-state library-onboarding">
              <CollectionIcon />
              <h3>Start with a collection.</h3>
              <p>Group PDFs by a topic, project, or question you’re exploring.</p>
              <Button className="library-primary" onClick={(event) => openDialog(null, event.currentTarget)}>
                <span aria-hidden="true">+</span> New collection
              </Button>
            </div>
          ) : matches.length === 0 ? (
            <div className="library-state">
              <h3>No matching collections.</h3>
              <p>Try a different collection name or clear your search.</p>
              <Button onClick={() => { setSearch(""); searchInput.current.focus(); }}>Clear search</Button>
            </div>
          ) : (
            <div className="library-grid">
              {matches.map((collection) => (
                <CollectionCard
                  key={collection.id}
                  collection={collection}
                  open={openMenu === collection.id}
                  onOpenChange={(open) => setOpenMenu(open ? collection.id : null)}
                  onDelete={openDialog}
                  onRename={(item, trigger) => openDialog(item, trigger, true)}
                />
              ))}
            </div>
          )}
        </section>
      )}

      {dialog && (
        <CollectionDialog collection={dialog.collection} rename={dialog.renaming}
          onSubmit={submitDialog} onClose={closeDialog} />
      )}
    </div>
  );
}
