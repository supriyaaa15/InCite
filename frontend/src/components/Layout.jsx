import { useEffect, useRef, useState } from "react";
import { Link, Outlet, useLocation, useMatch } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import useCollectionLibrary from "../hooks/useCollectionLibrary";
import ThemeSelector from "./ThemeSelector";
import { Button, IconButton } from "./ui";

function SidebarContent({ currentLibrary, collections, activeCollectionId, onNavigate, onClose }) {
  const { user, logout } = useAuth();

  return (
    <div className="sidebar-content">
      <div className={onClose ? "mobile-menu-header" : undefined}>
        <Link to="/" className="shell-brand" onClick={onNavigate}>
          <span className="book-mark" aria-hidden="true" />
          <span className="shell-wordmark">InCite</span>
        </Link>
        {onClose && <IconButton label="Close navigation" onClick={onClose}>{"\u00d7"}</IconButton>}
      </div>
      <nav aria-label="Workspace navigation">
        <Link
          to="/"
          className="sidebar-link"
          aria-current={currentLibrary ? "page" : undefined}
          title="Research library"
          onClick={onNavigate}
        >
          <span className="library-icon" aria-hidden="true" />
          <span className="sidebar-link-label">Research library</span>
        </Link>
      </nav>
      {collections.length > 0 && (
        <nav className="sidebar-collections" aria-label="Collection shortcuts">
          <h2>Collections</h2>
          <ul>
            {collections.map((collection) => (
              <li key={collection.id}>
                <Link
                  to={`/collections/${collection.id}`}
                  aria-current={collection.id === activeCollectionId ? "location" : undefined}
                  title={collection.name}
                  onClick={onNavigate}
                >
                  {collection.name}
                </Link>
              </li>
            ))}
          </ul>
        </nav>
      )}
      <div className="sidebar-footer">
        <ThemeSelector />
        <div className="sidebar-account">
          {user?.email && <span>{user.email}</span>}
          <Button onClick={logout}>Log out</Button>
        </div>
      </div>
    </div>
  );
}

export default function Layout() {
  const { token } = useAuth();
  const library = useCollectionLibrary(token);
  const collections = library.status === "ready"
    ? [...library.collections].sort((left, right) => new Date(right.created_at) - new Date(left.created_at))
    : [];
  const { pathname } = useLocation();
  const workspace = useMatch("/collections/:collectionId/chat");
  const isLibrary = pathname === "/";
  const activeCollectionId = useMatch("/collections/:collectionId/*")?.params.collectionId;
  const [compact, setCompact] = useState(false);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const drawer = useRef(null);

  useEffect(() => {
    const desktop = window.matchMedia("(min-width: 56rem)");
    function closeOnDesktop(event) {
      if (event.matches && drawer.current?.open) drawer.current.close();
    }
    desktop.addEventListener("change", closeOnDesktop);
    return () => desktop.removeEventListener("change", closeOnDesktop);
  }, []);

  function openDrawer() {
    if (drawer.current.open) return;
    drawer.current.showModal();
    setDrawerOpen(true);
  }

  function closeDrawer() {
    drawer.current.close();
  }

  if (workspace) {
    return (
      <>
        <a className="skip-link" href="#research-conversation">Skip to conversation</a>
        <main id="workspace-main" className="research-shell-main" tabIndex={-1}>
          <Outlet context={library} />
        </main>
      </>
    );
  }

  return (
    <div className="workspace-shell" data-sidebar={compact ? "compact" : "expanded"}>
      <a className="skip-link" href="#workspace-main">Skip to content</a>
      <aside className="workspace-sidebar" id="workspace-sidebar" aria-label="Sidebar">
        <SidebarContent currentLibrary={isLibrary} collections={collections} activeCollectionId={activeCollectionId} />
      </aside>
      <div>
        <header className="workspace-topbar">
          <div className="workspace-desktop-only">
            <IconButton
              label={compact ? "Expand sidebar" : "Collapse sidebar"}
              aria-controls="workspace-sidebar"
              aria-expanded={!compact}
              onClick={() => setCompact((previous) => !previous)}
            >
              <span className="sidebar-toggle-icon" />
            </IconButton>
          </div>
          <div className="workspace-mobile-only">
            <IconButton
              label="Open navigation"
              aria-controls="workspace-mobile-menu"
              aria-haspopup="dialog"
              aria-expanded={drawerOpen}
              onClick={openDrawer}
            >
              <span className="sidebar-toggle-icon" />
            </IconButton>
          </div>
          <nav className="workspace-breadcrumb" aria-label="Breadcrumb">
            {isLibrary ? <span aria-current="page">Research library</span> : (
              <>
                <Link to="/">Research library</Link>
                <span aria-hidden="true">/</span>
                <span aria-current="page">Documents</span>
              </>
            )}
          </nav>
        </header>
        <main id="workspace-main" className="workspace-main" tabIndex={-1}><Outlet context={library} /></main>
      </div>
      <dialog
        ref={drawer}
        id="workspace-mobile-menu"
        className="workspace-mobile-menu"
        aria-label="Workspace navigation"
        onClose={() => setDrawerOpen(false)}
      >
        <SidebarContent
          currentLibrary={isLibrary}
          collections={collections}
          activeCollectionId={activeCollectionId}
          onNavigate={closeDrawer}
          onClose={closeDrawer}
        />
      </dialog>
    </div>
  );
}
