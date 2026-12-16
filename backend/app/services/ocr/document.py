"""PDF and image intake (Phase 4, steps 1-2).

PyMuPDF rather than pdf2image/Poppler: PyMuPDF ships self-contained wheels, so
PDF rasterisation works in a slim container and on a developer machine with no
system packages. The audit records this as a deliberate dependency decision.
"""
from __future__ import annotations

import io
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

import fitz  # PyMuPDF

from app.core.errors import UploadRejectedError, ValidationError
from app.core.logging import get_logger

logger = get_logger(__name__)

IMAGE_TYPES = {"image/jpeg", "image/jpg", "image/png"}
PDF_TYPE = "application/pdf"

#: Magic bytes, checked because a browser-supplied content type is advisory.
_SIGNATURES: Tuple[Tuple[bytes, str], ...] = (
    (b"%PDF-", PDF_TYPE),
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"\xff\xd8\xff", "image/jpeg"),
)


@dataclass
class RenderedPage:
    page_number: int
    image_bytes: bytes
    width: int
    height: int
    content_type: str = "image/png"
    #: Text layer found in the PDF, if any. A *digital* PDF (typed, not
    #: scanned) needs no OCR at all, which saves an entire provider call.
    embedded_text: Optional[str] = None


def _normalise_type(content_type: str) -> str:
    """Collapse the image/jpg alias onto the canonical image/jpeg."""
    return "image/jpeg" if content_type == "image/jpg" else content_type


def sniff_content_type(data: bytes) -> Optional[str]:
    for signature, content_type in _SIGNATURES:
        if data.startswith(signature):
            return content_type
    return None


def validate_upload(
    data: bytes,
    *,
    declared_content_type: str,
    filename: str,
    max_bytes: int,
    allowed_types: List[str],
) -> str:
    """Validate an upload and return its *actual* content type.

    The declared type is not trusted: the file's magic bytes decide. A PDF
    renamed to .png would otherwise reach the image decoder and fail obscurely.
    """
    if not data:
        raise ValidationError(f"{filename}: file is empty")
    if len(data) > max_bytes:
        raise UploadRejectedError(
            f"{filename}: file is {len(data) / 1048576:.1f} MB, which exceeds the "
            f"{max_bytes / 1048576:.0f} MB limit",
            details={"size_bytes": len(data), "max_bytes": max_bytes},
        )

    actual = sniff_content_type(data)
    if actual is None:
        raise ValidationError(
            f"{filename}: not a recognised PDF, PNG or JPEG file",
            details={"declared_content_type": declared_content_type},
        )
    normalised = _normalise_type(actual)
    allowed = {_normalise_type(t) for t in allowed_types}
    if normalised not in allowed:
        raise UploadRejectedError(
            f"{filename}: {normalised} files are not accepted. Allowed: "
            f"{', '.join(sorted(allowed))}",
            details={"detected_content_type": normalised},
        )
    if declared_content_type and normalised != _normalise_type(declared_content_type):
        logger.info(
            "upload_content_type_mismatch filename=%s declared=%s actual=%s",
            filename, declared_content_type, normalised,
        )
    return normalised


def count_pdf_pages(pdf_bytes: bytes) -> int:
    with fitz.open(stream=pdf_bytes, filetype="pdf") as doc:
        return doc.page_count


def render_pdf_pages(
    pdf_bytes: bytes,
    *,
    dpi: int = 200,
    max_pages: int = 60,
    first_page: int = 1,
    last_page: Optional[int] = None,
) -> List[RenderedPage]:
    """Rasterise a PDF to page images.

    200 dpi is the default because Devanagari matras (the small vowel marks
    above and below the line) start to disappear below about 150 dpi, while
    300 dpi roughly doubles the bytes sent to an OCR provider for little
    recognition gain on ballpoint handwriting.
    """
    pages: List[RenderedPage] = []
    zoom = dpi / 72.0
    matrix = fitz.Matrix(zoom, zoom)

    with fitz.open(stream=pdf_bytes, filetype="pdf") as doc:
        if doc.needs_pass:
            raise ValidationError(
                "This PDF is password protected. Remove the password and re-upload."
            )
        total = doc.page_count
        if total > max_pages:
            raise UploadRejectedError(
                f"PDF has {total} pages, which exceeds the {max_pages}-page limit "
                f"for a single answer sheet",
                details={"page_count": total, "max_pages": max_pages},
            )
        end = min(last_page or total, total)
        for index in range(first_page - 1, end):
            page = doc.load_page(index)
            pixmap = page.get_pixmap(matrix=matrix, alpha=False)
            embedded = (page.get_text("text") or "").strip()
            pages.append(
                RenderedPage(
                    page_number=index + 1,
                    image_bytes=pixmap.tobytes("png"),
                    width=pixmap.width,
                    height=pixmap.height,
                    embedded_text=embedded or None,
                )
            )
    return pages


def pdf_has_text_layer(pdf_bytes: bytes, *, min_chars: int = 200) -> bool:
    """Whether the PDF already carries extractable text.

    A question paper exported from a word processor does; a scanned answer
    script does not. Used to skip OCR where it would be pure waste.
    """
    try:
        with fitz.open(stream=pdf_bytes, filetype="pdf") as doc:
            chars = 0
            for index in range(min(doc.page_count, 5)):
                chars += len((doc.load_page(index).get_text("text") or "").strip())
                if chars >= min_chars:
                    return True
    except Exception as exc:  # noqa: BLE001
        logger.warning("pdf_text_layer_probe_failed error=%s", type(exc).__name__)
    return False


def extract_pdf_text(pdf_bytes: bytes, *, max_pages: int = 40) -> str:
    with fitz.open(stream=pdf_bytes, filetype="pdf") as doc:
        chunks = [
            doc.load_page(i).get_text("text") or ""
            for i in range(min(doc.page_count, max_pages))
        ]
    return "\n".join(chunks).strip()


def load_image_page(
    image_bytes: bytes, *, page_number: int = 1, content_type: str = "image/png"
) -> RenderedPage:
    """Wrap a single uploaded image as a page, normalising it to PNG."""
    with fitz.open(stream=image_bytes, filetype=_fitz_filetype(content_type)) as doc:
        pixmap = doc.load_page(0).get_pixmap(alpha=False)
        return RenderedPage(
            page_number=page_number,
            image_bytes=pixmap.tobytes("png"),
            width=pixmap.width,
            height=pixmap.height,
        )


def _fitz_filetype(content_type: str) -> str:
    return {
        "image/png": "png",
        "image/jpeg": "jpg",
        "image/jpg": "jpg",
        PDF_TYPE: "pdf",
    }.get(content_type, "png")


def to_pages(
    data: bytes,
    *,
    content_type: str,
    dpi: int = 200,
    max_pages: int = 60,
) -> List[RenderedPage]:
    """Normalise any accepted upload into an ordered list of page images."""
    if content_type == PDF_TYPE:
        return render_pdf_pages(data, dpi=dpi, max_pages=max_pages)
    return [load_image_page(data, content_type=content_type)]
