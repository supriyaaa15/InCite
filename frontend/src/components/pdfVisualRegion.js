const COORDINATES = "pymupdf-unrotated-cropbox-millipoints-v1";
const checksums = new WeakMap();

export function visualRegion(citation) {
  const region = citation?.kind === "figure" && citation.visual_region;
  if (region?.coordinates !== COORDINATES || !/^figure-v1-[0-9a-f]{64}$/.test(region.visual_id)
    || !Array.isArray(region.box) || region.box.length !== 4 || !region.box.every(Number.isSafeInteger)) {
    return null;
  }
  const [left, top, right, bottom] = region.box;
  return left >= 0 && top >= 0 && right > left && bottom > top ? region : null;
}

async function sha256(bytes) {
  const digest = await globalThis.crypto.subtle.digest("SHA-256", bytes);
  return Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, "0")).join("");
}

export async function verifiedVisualBox(pdf, citation) {
  const region = visualRegion(citation);
  if (!region || !globalThis.crypto?.subtle) return null;
  if (!checksums.has(pdf)) checksums.set(pdf, pdf.arrayBuffer().then(sha256));
  const checksum = await checksums.get(pdf);
  const key = JSON.stringify([citation.document_id.toLowerCase(), checksum, citation.page_number, region.box]);
  return region.visual_id === "figure-v1-" + await sha256(new TextEncoder().encode(key)) ? region.box : null;
}

export function projectVisualBox(box, view, userUnit, viewport) {
  const [left, bottom, right, top] = view;
  const [x0, y0, x1, y1] = box.map((coordinate) => coordinate / 1000);
  const width = (right - left) * userUnit;
  const height = (top - bottom) * userUnit;
  // The stored endpoints were rounded to the nearest millipoint.
  if (!(userUnit > 0 && width > 0 && height > 0) || x1 > width + 0.0005 || y1 > height + 0.0005
    || x0 >= width || y0 >= height) return null;
  const [a, b, c, d, e, f] = viewport.transform;
  const pdfLeft = left + x0 / userUnit;
  const pdfRight = left + Math.min(x1, width) / userUnit;
  const pdfTop = top - y0 / userUnit;
  const pdfBottom = top - Math.min(y1, height) / userUnit;
  const corners = [[pdfLeft, pdfTop], [pdfRight, pdfTop], [pdfRight, pdfBottom], [pdfLeft, pdfBottom]];
  const xs = corners.map(([x, y]) => a * x + c * y + e);
  const ys = corners.map(([x, y]) => b * x + d * y + f);
  const x = Math.min(...xs);
  const y = Math.min(...ys);
  return { left: x, top: y, width: Math.max(...xs) - x, height: Math.max(...ys) - y };
}
