/**
 * Turning an upload into page images.
 *
 * The model reads pictures, not PDFs, so every page that is going to be
 * transcribed has to be rasterised first. MuPDF does it in WebAssembly - no
 * system packages, no native build, no ImageMagick - which is what keeps the
 * deployment a plain `npm install`.
 *
 * Pages are rendered on demand, a batch at a time, straight from the stored
 * original. Keeping a PNG per page would be faster on the second read and
 * cost storage for every paper ever uploaded; the original has to be kept
 * anyway, so this re-reads it instead.
 */
import { AppError } from "./errors.js";

/**
 * MuPDF is loaded the first time a page actually has to be rendered.
 *
 * Its WebAssembly module claims around 50 MB the moment it is imported, and
 * most of this process's life is spent serving screens that render nothing.
 * Importing it lazily is the difference between idling at 60 MB and idling at
 * 120, which on a 512 MB instance is worth one line of indirection.
 */
let mupdf = null;
const engine = async () => (mupdf ??= await import("mupdf"));

/** A guard against a mis-upload, not a capability limit. */
export const MAX_PAGES = 60;

/**
 * Rasterising settings. 150 DPI keeps handwriting legible; JPEG at 78 is
 * a tenth of the equivalent PNG for the same pixels, and the payload is
 * base64-encoded into every model call, so the saving is paid twice.
 */
const DPI = 150;
const JPEG_QUALITY = 78;

/** The media type `renderPages` produces. */
export const PAGE_MEDIA_TYPE = "image/jpeg";

const isPdf = (bytes) => Buffer.from(bytes.subarray(0, 5)).toString("latin1") === "%PDF-";

/**
 * How many pages the upload has. Images are one page by definition.
 * Throws rather than silently truncating: pages dropped without saying so
 * would produce confidently wrong marks.
 */
export async function pageCount(file) {
  if (!isPdf(file.bytes)) return 1;
  const mupdf = await engine();
  const doc = mupdf.Document.openDocument(file.bytes, "application/pdf");
  try {
    const pages = doc.countPages();
    if (pages === 0) throw new AppError(422, "EMPTY_DOCUMENT", `${file.name} has no pages.`);
    if (pages > MAX_PAGES) {
      throw new AppError(
        422,
        "TOO_MANY_PAGES",
        `${file.name} has ${pages} pages; this handles up to ${MAX_PAGES} in one go. ` +
          "Split it and evaluate each part.",
        { page_count: pages, maximum: MAX_PAGES },
      );
    }
    return pages;
  } finally {
    doc.destroy();
  }
}

/** Render pages [offset, offset + count) to JPEG buffers. */
export async function renderPages(bytes, offset, count) {
  if (!isPdf(bytes)) return [Buffer.from(bytes)];

  const mupdf = await engine();
  const doc = mupdf.Document.openDocument(bytes, "application/pdf");
  const zoom = mupdf.Matrix.scale(DPI / 72, DPI / 72);
  const images = [];
  try {
    const last = Math.min(offset + count, doc.countPages());
    for (let index = offset; index < last; index += 1) {
      const page = doc.loadPage(index);
      // No alpha: a transparent background is dead weight in the upload and
      // renders as black wherever the model's decoder ignores it.
      const pixmap = page.toPixmap(zoom, mupdf.ColorSpace.DeviceRGB, false);
      images.push(Buffer.from(pixmap.asJPEG(JPEG_QUALITY, false)));
      pixmap.destroy();
      page.destroy();
    }
  } finally {
    doc.destroy();
  }
  return images;
}
