# InCite UI design

InCite is an AI research workspace for organizing PDFs, asking questions, and reading the sources used in an answer. Its visual identity is editorial, with forest green, sage, warm ivory, serif headings, and quiet controls. The product tagline is **Your documents. Deeper understanding.**

## Theme and tokens

[Theme tokens](../frontend/src/styles/tokens.css) define semantic color roles. Choose a color by its role in the interface before choosing a palette value.

- **Light** uses background `#F7F7F2`, surface `#FFFFFF`, sidebar `#EDF0E9`, primary `#244D3B`, accent `#47765B`, selected `#E0E9DE`, border `#DDE3D9`, text `#202822`, and muted text `#667269`.
- **Dark** uses background `#141A16`, surface `#1D2520`, sidebar `#19211B`, primary `#A3C9AA`, accent `#78A986`, selected `#2C4031`, border `#344239`, text `#E7EDE6`, and muted text `#A1B0A3`.
- Error, warning, success, focus, disabled, on-primary text, and control borders have their own tokens. Light sidebar secondary text has a darker semantic token for contrast on sage. The general muted color remains available on the page and surface.
- [ThemeContext](../frontend/src/context/ThemeContext.jsx) stores the preference as `incite_theme` and applies the resolved theme to the root element. The default follows the system, and the system option updates when the OS preference changes. Appearance is independent of authentication and stays selected after logout. Storage denial leaves the current theme usable.

## Type, space, and layout

Source Serif 4 is for headings and the wordmark, Inter for interface and body text, and IBM Plex Mono for technical metadata. Local fallback fonts preserve readability when hosted fonts are unavailable. Use the spacing scale derived from 4 px increments, the control radius for fields and buttons, and the panel radius for cards. The shell uses a fluid gutter with 17 rem expanded and 4.75 rem compact desktop navigation. Keep answer prose near the reading-width token and let the workspace around it use the screen.

[Layout](../frontend/src/components/Layout.jsx) owns navigation, account controls, and the content outlet. Existing protected URLs share one mounted shell. The library is the destination in the sidebar, and breadcrumbs preserve access to the current collection's documents from chat. Below 56 rem, a native modal dialog replaces the desktop sidebar. The existing chat keeps its conversation and history controls and stacks them on narrower screens.

## Components and accessibility

[Shared components](../frontend/src/components/ui.jsx) provide buttons and icon buttons, page headings, and simple loading, empty, and error states. Use labeled native inputs and selects, a real link for navigation, a button for an action, and a visible keyboard focus indicator. Keep destructive actions reachable without hover. Use status text alongside color, and let dialogs handle focus containment and Escape. Use the skip link to bypass navigation. Respect reduced motion for transitions and chat scrolling.

Retain the existing inputs and document badge markup until their screen-specific redesign. Forms and controls can use token-backed CSS without a JavaScript wrapper. The header and login appearance control share the same theme selector.

## Authentication

Login and signup share one screen at `/login`. The desktop brand panel uses
the forest-green palette, editorial headline, and three product capabilities.
Below 56 rem it becomes compact branding above a single-column form. The
illustration is CSS decoration. It carries no information and requires no
image assets.

Both forms use labeled native fields with email input hints and separate
current-password and new-password autocomplete values. Submission reads the
form directly so autofilled values are included. The password can be shown or
hidden with a keyboard-accessible button. Validation describes the affected
field and focuses the first invalid input. The form keeps one submission in
flight and reports that state through its submit button and a live status.

Login and registration errors stay on the form. A 401 only clears the session
and redirects when the failing request sent a Bearer token. Registration still
creates the account and then signs in using the existing API. The appearance
control shares the application's light, dark, and system preference.

## Research library

The library shows a count from the loaded collection list and formats each
collection's creation date. The responsive cards use real links and a separate
action disclosure. Long card titles are visually limited to two lines, while
the link retains the full accessible name. The desktop editorial heading is
44–48 px at the default root size, with separate fluid sizing on mobile.
Search and all four sort choices run on a copy of the
loaded list. Loading, an unavailable list, an empty library, and a search with
zero matches each have their own state.

One collection list lives in the protected shell. The library receives it
through the router outlet, and the desktop and mobile sidebars use the same
data for shortcuts. The shortcuts sort a copy newest-created first, independent
of the dashboard sort. Successful creation and deletion update the shared
list locally, so navigation and mutations need no second list request.

Create and delete use native modal dialogs. The create form trims the name
and validates the API's 1–200 character limit. Both dialogs show errors inline,
allow one submission at a time, and restore focus on dismissal. Escape is
available while no request is pending. Deletion retains existing chats. A
202 response removes the collection from the interface and reports that file
cleanup is pending. A failed request leaves the collection visible.

## Scope

The design foundation establishes tokens, appearance preferences, and the
responsive authenticated shell. The authentication phase redesigns login and
signup. The library phase redesigns the collection dashboard and adds sidebar
shortcuts. Document management and the three-panel chat redesign remain
separate phases. Later source work should label excerpts as sources supplied to
the answer and keep retrieval scores separate from answer accuracy.

PDF delivery and reliable jumps to physical pages need an authenticated file endpoint and stable citation-to-document IDs. Persisted renaming, true streaming, and server-wide search also need API work. The shell keeps the existing React, Vite, React Router, React Markdown, and CSS stack.
