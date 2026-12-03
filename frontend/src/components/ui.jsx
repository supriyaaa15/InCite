export function Button({ children, className = "", type = "button", ...props }) {
  return <button className={`ui-button ${className}`} type={type} {...props}>{children}</button>;
}

export function IconButton({ label, children, ...props }) {
  return (
    <Button className="ui-icon-button" aria-label={label} title={label} {...props}>
      <span aria-hidden="true">{children}</span>
    </Button>
  );
}

export function PageHeader({ children, title }) {
  return (
    <header className="page-header">
      <h1>{title}</h1>
      {children}
    </header>
  );
}

export function LoadingState({ children }) {
  return <p className="loading-state" role="status">{children}</p>;
}

export function EmptyState({ children }) {
  return <p className="empty-state">{children}</p>;
}

export function ErrorState({ children }) {
  return <div className="error-banner" role="alert">{children}</div>;
}
