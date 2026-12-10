import { Link } from "react-router-dom";
import ResourceActions from "./ResourceActions";

const creationDate = new Intl.DateTimeFormat(undefined, {
  month: "short", day: "numeric", year: "numeric",
});

export function CollectionIcon() {
  return <span className="collection-icon" aria-hidden="true"><span /></span>;
}

export default function CollectionCard({ collection, open, onOpenChange, onDelete, onRename }) {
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

      <ResourceActions label={`Actions for ${collection.name}`} className="library-card-actions"
        open={open} onOpenChange={onOpenChange}
        items={[
          { text: "Rename collection", action: (trigger) => onRename(collection, trigger) },
          { text: "Delete collection", action: (trigger) => onDelete(collection, trigger), destructive: true },
        ]} />
    </article>
  );
}
