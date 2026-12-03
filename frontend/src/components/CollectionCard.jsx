import { useEffect, useId, useRef } from "react";
import { Link } from "react-router-dom";

const creationDate = new Intl.DateTimeFormat(undefined, {
  month: "short", day: "numeric", year: "numeric",
});

export function CollectionIcon() {
  return <span className="collection-icon" aria-hidden="true"><span /></span>;
}

export default function CollectionCard({ collection, open, onOpenChange, onDelete }) {
  const menuId = useId();
  const actions = useRef(null);
  const trigger = useRef(null);

  useEffect(() => {
    if (!open) return;
    function dismissOutside(event) {
      if (!actions.current?.contains(event.target)) onOpenChange(false);
    }
    document.addEventListener("pointerdown", dismissOutside);
    return () => document.removeEventListener("pointerdown", dismissOutside);
  }, [open, onOpenChange]);

  function dismissWithKeyboard(event) {
    if (event.key !== "Escape" || !open) return;
    event.stopPropagation();
    onOpenChange(false);
    trigger.current?.focus();
  }

  const date = new Date(collection.created_at);
  const hasDate = Number.isFinite(date.getTime());

  return (
    <article className="library-card">
      <CollectionIcon />
      <h3>
        <Link className="library-card-link" to={`/collections/${collection.id}`} title={collection.name}>
          <span className="library-card-name">{collection.name}</span>
        </Link>
      </h3>
      {hasDate && (
        <p className="library-card-date">Created <time dateTime={date.toISOString()}>{creationDate.format(date)}</time></p>
      )}

      <div
        className="library-card-actions"
        ref={actions}
        onKeyDown={dismissWithKeyboard}
        onBlur={(event) => {
          if (open && !event.currentTarget.contains(event.relatedTarget)) onOpenChange(false);
        }}
      >
        <button
          ref={trigger}
          className="ui-button ui-icon-button"
          type="button"
          aria-label={`Actions for ${collection.name}`}
          aria-expanded={open}
          aria-controls={menuId}
          onClick={() => onOpenChange(!open)}
        >
          <span aria-hidden="true"><span className="collection-more-icon" /></span>
        </button>
        <div className="library-action-panel" id={menuId} hidden={!open}>
          <button type="button" onClick={() => onDelete(collection, trigger.current)}>
            Delete collection
          </button>
        </div>
      </div>
    </article>
  );
}
