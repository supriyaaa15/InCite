// Run against a Vite production build made with VITE_API_BASE_URL=/api.
// Usage: node tests/workspace-session.mjs [dist-directory]
// Requires Node with WebSocket and a local Chrome (or set CHROME_PATH).
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { createHash } from "node:crypto";
import { once } from "node:events";
import { mkdtemp, readFile, writeFile } from "node:fs/promises";
import { createServer } from "node:http";
import { tmpdir } from "node:os";
import { extname, join, resolve } from "node:path";
import { setTimeout as delay } from "node:timers/promises";

const dist = resolve(process.argv[2] ?? "dist");
const chromePath = process.env.CHROME_PATH ?? join(process.env.ProgramFiles ?? "", "Google/Chrome/Application/chrome.exe");
const profile = await mkdtemp(join(tmpdir(), "incite-session-chrome-"));
const first = "00000000-0000-4000-8000-000000000001";
const second = "00000000-0000-4000-8000-000000000002";
const other = "00000000-0000-4000-8000-000000000003";
const unauthorized = "00000000-0000-4000-8000-000000000004";
const created = "00000000-0000-4000-8000-000000000005";
const removed = "00000000-0000-4000-8000-000000000006";
const sessions = [
  { id: first, collection_id: "coastal", title: "Field notes" },
  { id: second, collection_id: "coastal", title: "Tide schedule" },
  { id: other, collection_id: "river", title: "River observations" },
  { id: removed, collection_id: "coastal", title: "Already deleted" },
];
const figureDocument = "00000000-0000-4000-8000-000000000099";
const citation = { document_name: "Synthetic field notes.pdf", page_number: 7, excerpt: "Record the tide at noon.", score: 0.8 };
const stored = new Map([
  [first, [{ role: "assistant", content: "The field notes discuss tides.", citations: [citation] }]],
  [second, [{ role: "assistant", content: "The tide schedule is attached.", citations: [] }]],
  [other, [{ role: "assistant", content: "The river level was recorded.", citations: [] }]],
]);
// The colored rectangles are independent pixel references for the real PDF.js canvas.
function figurePdf() {
  const stream = (content) => "<< /Length " + Buffer.byteLength(content) + " >>\nstream\n" + content + "\nendstream";
  const pages = "/Parent 2 0 R /Type /Page /MediaBox [0 0 400 800] /CropBox [30 50 330 750]";
  const objects = [
    "<< /Type /Catalog /Pages 2 0 R >>",
    "<< /Type /Pages /Kids [3 0 R 4 0 R 5 0 R] /Count 3 >>",
    "<< " + pages + " /Contents 6 0 R >>",
    "<< " + pages + " /Contents 7 0 R >>",
    "<< " + pages + " /Rotate 90 /UserUnit 1.5 /Contents 8 0 R >>",
    stream(""),
    stream("1 0 0 rg 90 230 105 64 re f 0 0 1 rg 200 100 65 45 re f"),
    stream("q 105 0 0 64 90 230 cm BI /W 2 /H 2 /CS /RGB /BPC 8 /F /AHx ID 00FF0000FF0000FF0000FF00> EI Q"),
  ];
  let pdf = "%PDF-1.7\n";
  const offsets = objects.map((object, index) => {
    const offset = Buffer.byteLength(pdf);
    pdf += (index + 1) + " 0 obj\n" + object + "\nendobj\n";
    return offset;
  });
  const xref = Buffer.byteLength(pdf);
  pdf += "xref\n0 " + (objects.length + 1) + "\n0000000000 65535 f \n";
  for (const offset of offsets) pdf += String(offset).padStart(10, "0") + " 00000 n \n";
  return Buffer.from(pdf + "trailer\n<< /Size " + (objects.length + 1) + " /Root 1 0 R >>\nstartxref\n" + xref + "\n%%EOF\n");
}
const figureBytes = figurePdf();
const digest = (data) => createHash("sha256").update(data).digest("hex");
const figureDigest = digest(figureBytes);
function visualCitation(page, bounds, extra = {}) {
  const box = bounds.map((coordinate) => coordinate * 1000);
  return {
    ...citation, kind: "figure", score: null, document_id: figureDocument, page_number: page,
    visual_region: { coordinates: "pymupdf-unrotated-cropbox-millipoints-v1", box,
      visual_id: "figure-v1-" + digest(JSON.stringify([figureDocument, figureDigest, page, box])) },
    ...extra,
  };
}
const red = visualCitation(2, [60, 456, 165, 520]);
const blue = visualCitation(2, [170, 605, 235, 650]);
const green = visualCitation(3, [90, 684, 247.5, 780]);
const outOfBounds = visualCitation(2, [400, 456, 515, 520]);
const mismatched = visualCitation(2, [60, 456, 165, 520], {
  visual_region: { ...red.visual_region, visual_id: "figure-v1-" + "0".repeat(64) },
});
const pageOnly = { ...citation, page_number: 2, document_id: figureDocument, excerpt: null };
let pdfReads = 0;
let pdfBytes = figureBytes;

const historyReads = [];
const sends = [];
const reference = "12345678123456781234567812345678";
let listReads = 0;
const types = { ".html": "text/html", ".js": "text/javascript", ".mjs": "text/javascript", ".css": "text/css" };
const server = createServer(async (req, res) => {
  const { pathname } = new URL(req.url, "http://127.0.0.1");
  const reply = (status, body) => res.writeHead(status, { "Content-Type": "application/json", "X-Request-ID": reference }).end(JSON.stringify(body));
  if (pathname === "/api/auth/me") return reply(200, { email: "synthetic@example.test" });
  if (pathname === "/api/documents/" + figureDocument + "/content") {
    if (req.headers.authorization !== "Bearer synthetic-token") return reply(401, {});
    pdfReads++;
    return res.writeHead(200, { "Content-Type": "application/pdf" }).end(pdfBytes);
  }
  if (pathname === "/api/collections") return reply(200, []);
  if (pathname === "/api/sessions") {
    listReads++;
    return reply(200, sessions);
  }
  const sessionMatch = pathname.match(/^\/api\/sessions\/([^/]+)(\/messages)?$/);
  if (sessionMatch) {
    const [, id, history] = sessionMatch;
    if (req.method === "DELETE" && sessions.some((item) => item.id === id)) {
      sessions.splice(sessions.findIndex((item) => item.id === id), 1);
      stored.delete(id);
      return res.writeHead(204).end();
    }
    if (history) {
      historyReads.push(id);
      return stored.has(id) ? reply(200, stored.get(id)) : reply(404, { detail: "Chat session not found" });
    }
  }
  const collection = pathname.match(/^\/api\/collections\/(coastal|river)(?:\/(documents|chat))?$/);
  if (collection) {
    const [, id, area] = collection;
    if (!area) return reply(200, { id, name: id, visual_qa_enabled: id === "coastal" });
    if (area === "documents") return reply(200, [{ id: figureDocument, filename: citation.document_name, status: "ready" }]);
    const chunks = [];
    for await (const chunk of req) chunks.push(chunk);
    const payload = JSON.parse(Buffer.concat(chunks));
    sends.push(payload);
    if (payload.message === "Trigger unavailable search") return reply(503, { detail: "Private database error sentinel" });
    if (payload.message === "Trigger unexpected failure") return reply(500, { detail: "Private database error sentinel" });
    const providerFailed = payload.message === "Trigger provider credential failure";
    const session = payload.session_id ?? created;
    if (payload.session_id === null) sessions.unshift({ id: created, collection_id: id, title: payload.message });
    const unavailable = payload.message === "Check missing attribution";
    const answer = {
      role: "assistant", content: providerFailed ? "The AI service is temporarily unavailable. Please try again later."
        : unavailable ? "A readable answer without attribution." : "The new answer is saved.",
      citations: payload.visual
        ? [{ ...citation, kind: "figure", document_id: figureDocument, page_number: 12, score: null }]
        : unavailable || providerFailed ? [] : [citation],
    };
    stored.set(session, [...(stored.get(session) ?? []), { role: "user", content: payload.message }, answer]);
    await delay(100);
    return reply(200, {
      session_id: session, message: answer.content, citations: answer.citations, confidence: providerFailed ? "error" : "high",
      source_attribution_unavailable: unavailable,
    });
  }
  if (pathname.startsWith("/api/")) return reply(404, { detail: "Synthetic route missing" });
  const filename = pathname.startsWith("/assets/") ? pathname.split("/").at(-1) : "index.html";
  try {
    const file = join(dist, pathname.startsWith("/assets/") ? "assets" : "", filename);
    res.writeHead(200, { "Content-Type": types[extname(file)] }).end(await readFile(file));
  } catch {
    res.writeHead(404).end();
  }
});

server.listen(0, "127.0.0.1");
await once(server, "listening");
const origin = "http://127.0.0.1:" + server.address().port;
const chrome = spawn(chromePath, [
  "--headless=new", "--remote-debugging-port=0", "--user-data-dir=" + profile,
  "--disable-background-networking", "--disable-sync", "--no-first-run", "--no-proxy-server",
  "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1", "about:blank",
], { windowsHide: true, stdio: "ignore" });
let startupError;
chrome.on("error", (error) => { startupError = error; });
let socket;

async function waitUntil(check, label) {
  for (let index = 0; index < 160; index++) {
    if (startupError) throw startupError;
    const value = await check();
    if (value) return value;
    await delay(125);
  }
  throw new Error("Timed out waiting for " + label);
}

try {
  const port = await waitUntil(
    () => readFile(join(profile, "DevToolsActivePort"), "utf8").then((value) => value.split(/\r?\n/)[0], () => null),
    "Chrome debugging port",
  );
  const tabs = await (await fetch("http://127.0.0.1:" + port + "/json/list")).json();
  socket = new WebSocket(tabs.find((tab) => tab.type === "page").webSocketDebuggerUrl);
  await once(socket, "open");
  let sequence = 0;
  const pending = new Map();
  function command(method, params = {}) {
    const id = ++sequence;
    return new Promise((resolve, reject) => {
      pending.set(id, { resolve, reject });
      socket.send(JSON.stringify({ id, method, params }));
    });
  }
  const browserErrors = [];
  socket.addEventListener("message", ({ data }) => {
    const message = JSON.parse(data);
    if (message.method === "Runtime.exceptionThrown") {
      browserErrors.push(message.params.exceptionDetails.exception?.description ?? message.params.exceptionDetails.text);
    }
    if (message.method === "Runtime.consoleAPICalled" && message.params.type === "error") {
      browserErrors.push(message.params.args.map((item) => item.description ?? item.value).join(" "));
    }
    if (message.method === "Fetch.requestPaused") {
      const { requestId, request } = message.params;
      const allowed = request.url.startsWith(origin + "/");
      void command(allowed ? "Fetch.continueRequest" : "Fetch.failRequest", {
        requestId, ...(!allowed && { errorReason: "BlockedByClient" }),
      }).catch(() => {});
    }
    const callback = pending.get(message.id);
    if (callback) {
      pending.delete(message.id);
      if (message.error) callback.reject(new Error(message.error.message));
      else callback.resolve(message.result);
    }
  });
  async function evaluate(expression) {
    const result = await command("Runtime.evaluate", { expression, returnByValue: true, userGesture: true });
    return result.exceptionDetails ? undefined : result.result.value;
  }
  const wait = (expression, label) => waitUntil(() => evaluate(expression), label);
  const click = (selector) => evaluate("document.querySelector(" + JSON.stringify(selector) + ").click()");
  const navigate = (id, collection = "coastal") => command("Page.navigate", {
    url: origin + "/collections/" + collection + "/chat" + (id === null ? "" : "?session=" + id),
  });
  const selected = (id) => wait("new URLSearchParams(location.search).get('session') === " + JSON.stringify(id), "selected URL");
  const contains = (selector, value) => wait(
    "document.querySelector(" + JSON.stringify(selector) + ")?.textContent.includes(" + JSON.stringify(value) + ")", value,
  );
  await command("Runtime.enable");
  await command("Page.enable");
  await command("Fetch.enable", { patterns: [{ urlPattern: "*" }] });
  await command("Page.addScriptToEvaluateOnNewDocument", { source: "localStorage.setItem('incite_token','synthetic-token');" });
  await command("Emulation.setDeviceMetricsOverride", { width: 1440, height: 1000, deviceScaleFactor: 1, mobile: false });

  await navigate(first);
  await contains(".research-thread", "The field notes discuss tides.");
  await contains(".research-source-card", "Page 7");
  assert.deepEqual(historyReads, [first]);
  await command("Page.reload");
  await waitUntil(() => historyReads.length === 2, "history after refresh");
  await contains(".research-source-card", "Record the tide at noon.");
  assert.equal(listReads, 2);
  await click('[title="Tide schedule"]');
  await selected(second);
  await contains(".research-thread", "The tide schedule is attached.");
  await evaluate("history.back()");
  await selected(first);
  await contains(".research-thread", "The field notes discuss tides.");
  await evaluate("history.forward()");
  await selected(second);
  await contains(".research-thread", "The tide schedule is attached.");

  await click("#research-new-chat");
  await selected(null);
  await wait("document.querySelectorAll('.research-message').length === 0 && !document.querySelector('textarea').disabled", "empty composer");
  const readsBeforeSend = historyReads.length;
  await evaluate(`(() => {
    const composer = document.querySelector("textarea");
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value").set.call(composer, "My new chat");
    composer.dispatchEvent(new Event("input", { bubbles: true }));
  })()`);
  await wait("!document.querySelector('.research-send').disabled", "send ready");
  await evaluate("document.querySelector('.research-send').click(); document.querySelector('.research-send').click()");
  await selected(created);
  assert.equal(historyReads.length, readsBeforeSend);
  await command("Page.reload");
  await waitUntil(() => historyReads.at(-1) === created, "restore new chat history");
  await contains(".research-thread", "The new answer is saved.");
  await contains(".research-source-card", "Page 7");
  assert.equal(await evaluate("document.querySelectorAll('.research-message').length"), 2);
  assert.deepEqual(sends, [{ message: "My new chat", session_id: null }]);

  await evaluate(`(() => {
    const composer = document.querySelector("textarea");
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value").set.call(composer, "Check missing attribution");
    composer.dispatchEvent(new Event("input", { bubbles: true }));
  })()`);
  await wait("!document.querySelector('.research-send').disabled", "attribution check ready");
  await click(".research-send");
  await contains(".research-attribution-notice", "Source attribution unavailable");
  assert.equal(await evaluate("document.querySelectorAll('.research-source-card').length"), 0);
  await command("Page.reload");
  await contains(".research-thread", "A readable answer without attribution.");
  await contains(".research-source-card", "Page 7");
  assert.equal(await evaluate("document.querySelectorAll('.research-attribution-notice').length"), 0);
  assert.deepEqual(sends.at(-1), { message: "Check missing attribution", session_id: created });

  async function sendErrorCase(text) {
    await evaluate(`(() => {
      const composer = document.querySelector("textarea");
      Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value").set.call(composer, ${JSON.stringify(text)});
      composer.dispatchEvent(new Event("input", { bubbles: true }));
    })()`);
    await wait("!document.querySelector('.research-send').disabled", "error test ready");
    await click(".research-send");
  }

  await sendErrorCase("Trigger provider credential failure");
  await contains(".research-thread", "Request reference: " + reference);
  await contains(".research-thread", "Answer unavailable");
  assert.equal(await evaluate("localStorage.getItem('incite_token')"), "synthetic-token");
  assert.equal(await evaluate("document.querySelector('textarea').value"), "");
  assert.equal(await evaluate("document.querySelectorAll('.research-source-card').length"), 0);

  await sendErrorCase("Trigger unavailable search");
  await wait("document.body.textContent.includes('InCite is temporarily unavailable.')", "503 visible");
  await wait("document.querySelector('textarea').value === 'Trigger unavailable search'", "503 draft restored");
  assert.equal(await evaluate("document.body.textContent.includes('Private database error sentinel')"), false);

  await sendErrorCase("Trigger unexpected failure");
  await wait("document.body.textContent.includes('Check chat history before trying again.')", "ambiguous save message");
  assert.equal(await evaluate("localStorage.getItem('incite_token')"), "synthetic-token");
  assert.equal(await evaluate("document.body.textContent.includes('Private database error sentinel')"), false);

  for (const [id, collection] of [[first, "river"], [unauthorized, "coastal"], ["invalid", "coastal"]]) {
    const reads = historyReads.length;
    await navigate(id, collection);
    await contains(".research-history-error", "This chat is unavailable in this collection.");
    assert.equal(await evaluate("document.querySelector('textarea').disabled"), true);
    assert.equal(historyReads.length, reads);
  }
  await navigate(removed);
  await contains(".research-history-error", "This chat is unavailable in this collection.");
  assert.equal(historyReads.at(-1), removed);
  await navigate(other, "river");
  await contains(".research-thread", "The river level was recorded.");
  await click('[aria-label="Actions for chat: River observations"]');
  await click('.library-action-panel:not([hidden]) button[data-destructive="true"]');
  await wait("!!document.querySelector('dialog[open] .library-danger')", "delete confirmation");
  await click("dialog[open] .library-danger");
  await selected(null);
  await wait("document.querySelectorAll('.research-message').length === 0", "empty chat after deletion");
  await navigate(other, "river");
  await contains(".research-history-error", "This chat is unavailable in this collection.");
  assert.equal(sends.length, 5);

  await navigate(created);
  await wait("!!document.querySelector('.research-figure-controls input[type=checkbox]')", "figure control ready");
  await click(".research-figure-controls input[type=checkbox]");
  await contains(".research-figure-controls", "to Groq for this message");
  await evaluate(`(() => {
    const composer = document.querySelector("textarea");
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value").set.call(composer, "Read the graph");
    composer.dispatchEvent(new Event("input", { bubbles: true }));
    const pdf = document.querySelector(".research-figure-page select");
    pdf.value = "${figureDocument}";
    pdf.dispatchEvent(new Event("change", { bubbles: true }));
  })()`);
  await wait("!!document.querySelector('.research-figure-page input[type=number]')", "physical page input");
  await evaluate(`(() => {
    const page = document.querySelector(".research-figure-page input");
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(page, "12");
    page.dispatchEvent(new Event("input", { bubbles: true }));
  })()`);
  assert.equal(await evaluate("document.querySelector('.research-send').disabled"), true);
  assert.equal(sends.length, 5);
  await click(".research-figure-controls > label:last-child input");
  await wait("!document.querySelector('.research-send').disabled", "consented figure request");
  await click(".research-send");
  await contains(".research-source-card", "Figure on page 12");
  await contains(".research-source-card", "Open PDF at page 12");
  assert.deepEqual(sends.at(-1), {
    message: "Read the graph", session_id: created,
    visual: { consent: true, page: { document_id: figureDocument, page_number: 12 } },
  });
  assert.equal(await evaluate("document.querySelector('.research-figure-controls > label:last-child input').checked"), false);
  await click(".research-figure-controls > label:first-child input");
  await evaluate(`(() => {
    const input = document.querySelector("textarea");
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value").set.call(input, "Which department issued the rubrics sheet?");
    input.dispatchEvent(new Event("input", { bubbles: true }));
  })()`);
  await click(".research-send");
  await waitUntil(() => sends.at(-1).message === "Which department issued the rubrics sheet?", "plain turn after visual turn");
  assert.deepEqual(sends.at(-1), {
    message: "Which department issued the rubrics sheet?", session_id: created,
  });
  stored.get(created).push({ role: "assistant", content: "Saved figure references.",
    citations: [red, blue, green, outOfBounds, mismatched, pageOnly] });
  await command("Page.reload");
  await contains(".research-thread", "Saved figure references.");
  await command("Emulation.setDeviceMetricsOverride", { width: 1440, height: 900, deviceScaleFactor: 1.75, mobile: false });

  async function openSource(index) {
    await wait("document.querySelectorAll('.research-source-open').length === 6", "restored source actions");
    await evaluate("document.querySelectorAll('.research-source-open')[" + index + "].click()");
    try {
      await wait("!!document.querySelector('.pdf-viewer-output canvas')", "rendered PDF");
    } catch (error) {
      const viewer = await evaluate("document.querySelector('.pdf-viewer')?.innerText");
      throw new Error("Synthetic PDF did not render. Requests: " + pdfReads + ". Viewer: " + viewer + ". Browser: " + browserErrors.join(" | "), { cause: error });
    }
  }
  function checkGeometry(channel) {
    const canvas = document.querySelector(".pdf-viewer-output canvas");
    const highlight = document.querySelector(".pdf-viewer-figure");
    if (!canvas || !highlight) return false;
    const { width, height } = canvas;
    const { data } = canvas.getContext("2d").getImageData(0, 0, width, height);
    let left = width, right = 0, top = height, bottom = 0;
    for (let y = 0; y < height; y++) for (let x = 0; x < width; x++) {
      const i = (y * width + x) * 4;
      if (data[i + channel] > 210 && data[i + ((channel + 1) % 3)] < 45 && data[i + ((channel + 2) % 3)] < 45) {
        left = Math.min(left, x); right = Math.max(right, x + 1);
        top = Math.min(top, y); bottom = Math.max(bottom, y + 1);
      }
    }
    if (left >= right || top >= bottom) return false;
    const rect = canvas.getBoundingClientRect();
    const edge = highlight.getBoundingClientRect();
    return [
      edge.left - rect.left - left * rect.width / width,
      edge.right - rect.left - right * rect.width / width,
      edge.top - rect.top - top * rect.height / height,
      edge.bottom - rect.top - bottom * rect.height / height,
    ].every((delta) => Math.abs(delta) < 2);
  }
  const geometry = (channel, label) => wait("(" + checkGeometry.toString() + ")(" + channel + ")", label);
  function switchFigure(id) {
    const select = [...document.querySelectorAll(".pdf-viewer-toolbar select")]
      .find((element) => element.closest("label").textContent.startsWith("Cited figure"));
    select.value = id;
    select.dispatchEvent(new Event("change", { bubbles: true }));
  }
  const chooseFigure = (item) => evaluate("(" + switchFigure.toString() + ")(" + JSON.stringify(item.visual_region.visual_id) + ")");
  function enterDraft() {
    const input = document.querySelector("textarea");
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value").set.call(input, "Unsent figure draft");
    input.dispatchEvent(new Event("input", { bubbles: true }));
  }
  const clickReaderButton = (text) => evaluate("[...document.querySelectorAll('.pdf-viewer button')]"
    + ".find(x => x.textContent.trim() === " + JSON.stringify(text) + ").click()");
  // Exercise traditional scrollbars even where Chrome defaults to overlay scrollbars.
  await evaluate(`(() => {
    const style = document.createElement("style");
    style.textContent = ".pdf-viewer-scroll::-webkit-scrollbar {width:17px;height:17px}";
    document.head.append(style);
  })()`);
  async function stableOpen(index) {
    const reads = pdfReads;
    await evaluate(`(() => {
      const frames = { canvases: new Set(), blank: 0 };
      window.readerFrames = frames;
      const sample = () => {
        if (frames.done) return;
        const canvas = document.querySelector(".pdf-viewer-output canvas");
        if (canvas) frames.canvases.add(canvas);
        else if (frames.canvases.size) frames.blank++;
        requestAnimationFrame(sample);
      };
      requestAnimationFrame(sample);
    })()`);
    await openSource(index);
    await delay(650);
    const frames = await evaluate(`(() => {
      const frames = window.readerFrames;
      frames.done = true;
      return [frames.canvases.size, frames.blank];
    })()`);
    assert.deepEqual(frames, [1, 0], "Opening a long page paints once with no blank frames after paint");
    assert.equal(pdfReads, reads + 1);
  }
  async function rerender(action, channel, label) {
    await evaluate("window.previousPdfCanvas = document.querySelector('.pdf-viewer-output canvas')");
    await action();
    await wait("!!document.querySelector('.pdf-viewer-output canvas') && document.querySelector('.pdf-viewer-output canvas') !== window.previousPdfCanvas", label + " repaints");
    await geometry(channel, label);
  }
  await evaluate("(" + enterDraft.toString() + ")()");
  await stableOpen(0);
  await geometry(0, "vector crop aligns with pixels");
  assert.equal(await evaluate("document.querySelector('.pdf-viewer-scroll').scrollTop > 0"), true);
  await rerender(() => click('[aria-label="Zoom in"]'), 0, "zoomed vector alignment");
  await rerender(() => clickReaderButton("Full screen"), 0, "fullscreen alignment");
  await rerender(() => clickReaderButton("Fit width"), 0, "fit-width alignment");
  await chooseFigure(blue);
  await geometry(2, "second figure on the same page");
  await chooseFigure(green);
  await geometry(1, "rotated CropBox raster alignment with UserUnit");
  await command("Emulation.setDeviceMetricsOverride", { width: 390, height: 740, deviceScaleFactor: 2, mobile: false });
  await geometry(1, "390 px resize alignment");
  if (process.env.INCITE_PDF_SCREENSHOT) {
    const screenshot = await command("Page.captureScreenshot", { format: "png" });
    await writeFile(process.env.INCITE_PDF_SCREENSHOT, Buffer.from(screenshot.data, "base64"));
  }
  await chooseFigure(red);
  await chooseFigure(green);
  await chooseFigure(blue);
  await geometry(2, "latest rapid switch wins");
  await click('[aria-label="Previous page"]');
  await wait("!!document.querySelector('canvas[aria-label=\"Physical PDF page 1\"]')", "blank physical page");
  assert.equal(await evaluate("!!document.querySelector('.pdf-viewer-figure')"), false);
  await chooseFigure(red);
  await geometry(0, "reselect restores highlight");
  assert.equal(pdfReads, 1);
  for (const invalid of [outOfBounds, mismatched]) {
    await chooseFigure(invalid);
    await delay(200);
    assert.equal(await evaluate("!!document.querySelector('.pdf-viewer-figure')"), false);
    await chooseFigure(red);
    await geometry(0, "restore after invalid region");
  }
  await command("Emulation.setDeviceMetricsOverride", { width: 1440, height: 900, deviceScaleFactor: 1, mobile: false });
  await clickReaderButton("Close PDF");
  await wait("!document.querySelector('.pdf-viewer-dialog')", "dialog closed");
  assert.equal(await evaluate("document.querySelector('textarea').value"), "Unsent figure draft");
  await evaluate("document.querySelectorAll('.research-source-card')[5].open = true");
  await wait("document.querySelectorAll('.research-source-card')[5].innerText.includes('Excerpt unavailable.')",
    "legacy citation explains the missing excerpt");
  await stableOpen(5);
  assert.equal(await evaluate("!!document.querySelector('.pdf-viewer-figure')"), false);
  await clickReaderButton("Close PDF");
  await wait("!document.querySelector('.pdf-viewer-dialog')", "page-only dialog closed");
  pdfBytes = Buffer.concat([figureBytes, Buffer.from("\n% replaced PDF bytes\n")]);
  await openSource(0);
  await delay(250);
  assert.equal(await evaluate("!!document.querySelector('.pdf-viewer-figure')"), false);
  console.log("Passed real PDF.js figure geometry, history, page fallback, zoom, resize, fullscreen, and byte-identity checks.");
  console.log("Passed workspace restoration, citation subsets, missing attribution, history navigation, one create, unavailable sessions, provider session preservation, safe API errors, and per-turn figure consent with a physical-page citation.");
} finally {
  socket?.close();
  chrome.kill();
  server.closeAllConnections();
  server.close();
}
