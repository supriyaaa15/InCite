# InCite UI design

InCite is a workspace for organizing PDFs, asking questions, and reading the sources used in an answer. Its visual identity is editorial, with forest green, sage, warm ivory, serif headings, and quiet controls. The product tagline is **Your documents. Deeper understanding.**

## Theme and tokens

[Theme tokens](../frontend/src/styles/tokens.css) define semantic color roles. Choose a color by its role in the interface before choosing a palette value.

- **Light** uses background `#F7F7F2`, surface `#FFFFFF`, sidebar `#EDF0E9`, primary `#244D3B`, accent `#47765B`, selected `#E0E9DE`, border `#DDE3D9`, text `#202822`, and muted text `#667269`.
- **Dark** uses background `#141A16`, surface `#1D2520`, sidebar `#19211B`, primary `#A3C9AA`, accent `#78A986`, selected `#2C4031`, border `#344239`, text `#E7EDE6`, and muted text `#A1B0A3`.
- Error, warning, success, focus, disabled, on-primary text, and control borders have their own tokens. Light sidebar secondary text has a darker semantic token for contrast on sage. The general muted color remains available on the page and surface.
- [ThemeContext](../frontend/src/context/ThemeContext.jsx) stores the preference as `incite_theme` and applies the resolved theme to the root element. The default follows the system, and the system option updates when the OS preference changes. Appearance is independent of authentication and stays selected after logout. Storage denial leaves the current theme usable.

## Type, space, and layout

Source Serif 4 is for headings and the wordmark, Inter for interface and body text, and IBM Plex Mono for technical metadata. Local fallback fonts preserve readability when hosted fonts are unavailable. Use the spacing scale derived from 4 px increments, the control radius for fields and buttons, and the panel radius for cards. The shell uses a fluid gutter with 17 rem expanded and 4.75 rem compact desktop navigation. Keep answer prose near the reading-width token and let the workspace around it use the screen.

[Layout](../frontend/src/components/Layout.jsx) owns the protected shell and content outlet. Outside chat, the library sidebar becomes a native dialog below 56 rem. The chat route uses the full viewport and replaces that sidebar with its own research navigation, which keeps access to the library, collection documents, theme, and account controls.

## Components and accessibility

[Shared components](../frontend/src/components/ui.jsx) provide buttons and icon buttons, page headings, and simple loading, empty, and error states. Use labeled native inputs and selects, a real link for navigation, a button for an action, and a visible keyboard focus indicator. Keep destructive actions reachable without hover. Use status text alongside color, and let dialogs handle focus containment and Escape. Use the skip link to bypass navigation. Respect reduced motion for transitions and chat scrolling.

Forms and controls can use token-backed CSS without a JavaScript wrapper. Login, signup, and authenticated headers share a one-click light or dark switch and an adjacent keyboard-accessible disclosure for Follow system. The preference remains local across authentication and refresh.

## Authentication

Login and signup share one screen at `/login`. The desktop brand panel uses
the forest-green palette, editorial headline, and three product capabilities.
Below 56 rem it becomes compact branding above a single-column form. The
illustration is CSS decoration. It carries no information and requires no
image assets.

Both forms use labeled native fields with email input hints and separate
current-password and new-password autocomplete values. Submission reads the
form directly so autofilled values are included. The password can be shown or
hidden with a keyboard-accessible eye icon button with an explicit label and
tooltip. Validation describes the affected
field and focuses the first invalid input. The form keeps one submission in
flight and reports that state through its submit button and a live status.

Login and registration errors stay on the form. A 401 only clears the session
and redirects when the failing request sent a Bearer token. Registration still
creates the account and then signs in using the existing API. The appearance
control shares the application's light, dark, and system preference.

Signup adds Full name above the email field. Sign-in still uses email and
password. The library and workspace reuse one account footer that shows
the saved name and initials, or the email identifier for an older account
without a name. Its disclosure provides Edit profile, Change password, and
Log out, and closes on Escape, outside interaction, or focus leaving the control.

Settings use a native modal with keyboard-selectable Profile and Security
tabs. Profile keeps the registered email read-only and updates the shared
identity as soon as the server saves the name. Security provides individual
visibility buttons, password-manager autocomplete, and inline validation.
A successful password change returns the browser to sign-in. In a mobile
drawer, closing settings restores focus to the account control.

Account settings passed the production build and mocked Chrome checks for
signup, immediate and persisted name updates, password validation and sign-out,
keyboard tab selection, Escape, and focus restoration. The checks covered
desktop, the compact sidebar, and workspace drawers at 320 and 390 px. Theme
checks covered light, dark, and changes to the system preference. Native
mobile keyboards and screen readers were outside this pass.

Synthetic previews for visual review

- Signup in [light](screenshots/account-signup-light.webp) and [dark](screenshots/account-signup-dark.webp).
- Account menu in [light](screenshots/account-menu-light.webp) and [dark](screenshots/account-menu-dark.webp).
- Profile settings in [light](screenshots/account-profile-light.webp) and [dark](screenshots/account-profile-dark.webp).
- Security settings in [light](screenshots/account-security-light.webp), [dark](screenshots/account-security-dark.webp), and [mobile dark](screenshots/account-mobile-security-dark.webp).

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
Collection shortcuts fill the available sidebar height while the account
footer stays anchored. Workspace chats and documents share one navigation
scroll area. These regions, the conversation, and sources use thin,
theme-aware scrollbars and native keyboard scrolling.

Create and delete use native modal dialogs. The create form trims the name
and validates the API's 1–200 character limit. Both dialogs show errors inline,
allow one submission at a time, and restore focus on dismissal. Escape is
available while no request is pending. Deletion retains existing chats. A
202 response removes the collection from the interface and reports that file
cleanup is pending. A failed request leaves the collection visible.

Collection cards offer **Rename collection** in their action menu. The shared
dialog prefills the name, validates the trimmed value, and keeps API errors
inline. After a successful save the library replaces the returned collection by
ID, keeping the visible cards, name search and sorting, and sidebar shortcuts in
sync.

## Collection documents

The collection page shows the collection name and links to the existing chat
route through **Open workspace**. The summary counts all loaded documents
before search filters the visible rows by filename. Rows show the backend's
processing, ready, or failed status, page counts when available, and any
processing error the API returns. Filenames wrap within their column and
show an ellipsis after two lines, including names with no spaces. The heading
still exposes the full filename to assistive technology. Hovering or focusing
the heading reveals the full name, and Escape dismisses the tooltip. Deletion
confirmation also shows the full name.

Drag and drop and the keyboard-accessible file picker use the same single-PDF
upload. The browser checks basic file type hints. The server enforces the
configured file size and page limits and validates the PDF itself. The upload
area displays the default 20 MB limit. Upload activity is separate from
ingestion status.
**Open workspace** remains available when the collection is empty or has no
ready documents.

The page refreshes the document list every three seconds after the previous
request completes while at least one document is processing. A refresh error
leaves the last known statuses visible and offers a retry. Leaving the
collection cancels outstanding page requests and polling timers. An upload or
deletion already accepted by the server can still finish after navigation.

Document deletion uses the same native modal pattern as collection deletion.
Confirmation explains what is removed from retrieval and that existing chats
are kept. A successful 202 response hides the row and reports pending cleanup.
An API failure leaves the row visible and the dialog open for retry or
cancellation.

Ready documents offer **View PDF** in the document library. The authenticated
preview opens in a keyboard-dismissible dialog and includes a download action.
Processing and failed rows keep their existing status and actions.

## Research workspace

The existing chat route shows research navigation, the conversation, and
sources side by side from 72 rem. The desktop side panels can be collapsed
independently with labeled icon buttons. Pointer handles and keyboard
separators resize each panel. Arrow keys move the divider in 16 px steps,
Shift makes a larger step, and Home and End select the current limits.
Navigation spans 220–390 px and sources 240–430 px, with a 500 px minimum
conversation at desktop sizes. Preferred widths and visibility are saved
locally. A reopened panel returns to its saved width when there is room.
The composer and wide Markdown regions gain
space when panels close, with prose kept near the reading-width token.

On narrower screens, navigation and sources open as native modal drawers
with Escape dismissal and focus restoration. The transcript scrolls
independently from the composer. The narrow layout responds to visual
viewport resize events where the browser supports them.

Navigation shows the current collection's chats and the ready count from
the document API. It refreshes document statuses while a PDF is processing.
With no ready PDFs, the workspace links to document management and keeps
stored conversations available. New messages and follow-ups share one send
path. A failed network request restores the draft for review and never
resends it automatically.

Chat deletion uses the same modal pattern as document and collection
deletion. It shows the title and keeps failures inline. A successful delete
of the active chat returns to a new conversation. Dismissing the dialog
restores focus to its trigger, or to New chat when that trigger was removed.

Each reply's source button selects that reply's citation array. A successful
live response becomes the selected reply. Loading a saved conversation
initially shows its latest reply with stored citations when available. A
failed new generation selects its own no-sources state. Earlier replies and
their stored sources remain selectable. Source numbers identify cards within
the selected reply. The filename is the primary label, with the physical PDF
page below it and the excerpt inside the disclosure. Long names show two lines
when collapsed and remain available to assistive technology, in the hover
tooltip, and when the disclosure is focused by keyboard or expanded. Cards
show retrieved passages. They do not verify support for individual claims.

Assistant replies use a quiet divider and readable Markdown typography.
User messages use compact, right-aligned bubbles that fit short text and
wrap long or multiline text. The accessible author label remains on the
message. The workspace styles headings and lists,
and puts wide code blocks and standard standalone pipe tables in locally
scrollable regions. The composer combines the textarea with a labeled arrow
button and shows when an answer is being prepared. Enter sends a message and
Shift+Enter starts a new line.

Chat rows offer **Rename chat** and **Delete chat** in a single action menu.
The rename dialog prefills the saved title and accepts up to 120 characters.
Enter submits and Escape cancels before submission. While a save is in progress
the dialog blocks duplicate submissions. It uses the existing theme tokens and
focus restoration. A successful save updates the chat row and conversation
heading from the API response while keeping the selected URL, draft, messages,
and selected sources.

New citation cards with a document UUID and physical page can open their PDF in
the existing Sources panel. Verified Windows Chrome and Edge configurations
offer **Open PDF at page N**. Browsers outside those configurations offer
**View PDF** and show the cited page for manual navigation. Browsers without
inline PDF support can download the PDF. Older citations without a UUID keep
their excerpts and page labels. A deleted PDF leaves its saved excerpt visible
and opens an unavailable state if the reader tries to view the original.

The PDF viewer fetches the original bytes with the authenticated API client and
uses a temporary Blob URL. It cancels stale requests and revokes URLs when the
file or account changes, the panel or dialog closes, or the viewer unmounts.
The Sources panel still collapses, resizes, and opens as a drawer on smaller
screens. Preview actions preserve the selected conversation, draft, and sources.

## Release verification

Before the final usability refinements, headless Chrome exercised the built frontend against FastAPI with disposable
PostgreSQL, temporary Chroma and upload storage, and synthetic research data.
The journey covered sign-up, session persistence, collection navigation, PDF
upload, processing-to-ready transitions, actual MiniLM embeddings and hybrid
retrieval, physical page references, saved chat history, and document and
collection cleanup. The provider was mocked at the backend boundary.

The final interface passed the production build and mocked Chrome checks at
320, 390, 768, 1024, and 1440 px. The backend suites passed all 242 tests. The
earlier integrated run logged a non-blocking Chroma/PostHog telemetry warning.
Mobile navigation and drawers were exercised in Chrome's emulated viewport. Native mobile keyboards,
screen-reader interaction, and live-provider behavior remain unverified for
this release. The [screenshot gallery](../README.md#interface-gallery) uses
separate fictional fixtures. See the
[engineering log](engineering-log.md#ui-redesign-release-verification) for
details.

## Scope

The design foundation establishes tokens, appearance preferences, and the
responsive authenticated shell. The authentication phase redesigns login and
signup. The library phase redesigns the collection dashboard and adds sidebar
shortcuts. The collection detail phase redesigns PDF upload and document
management. The workspace phase introduces the three panels and retains the
existing answer, comparison, recommendation, and citation response contracts.

Exact embedded PDF page jumps depend on the browser viewer. True streaming and server-wide search need API work. The shell keeps the existing React, Vite, React Router, React Markdown, and CSS stack.
