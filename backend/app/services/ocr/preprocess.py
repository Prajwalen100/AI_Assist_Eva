"""Image preprocessing for handwritten answer sheets (Phase 4, steps 3-8).

Scanned and phone-photographed answer sheets arrive rotated, skewed, keystoned,
unevenly lit and noisy. Every one of those degrades Devanagari recognition,
where the shirorekha (the horizontal headline joining letters) is the main
structural cue an engine keys on - a few degrees of skew turns it into a
staircase.

The original page image is never modified. Each function returns a new array
and the pipeline writes derivatives to separate storage keys.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np

from app.core.logging import get_logger

logger = get_logger(__name__)


@dataclass
class PreprocessResult:
    image: "np.ndarray"
    rotation_applied: float = 0.0
    perspective_corrected: bool = False
    steps: List[str] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_metadata(self) -> Dict[str, Any]:
        return {
            "rotation_applied": self.rotation_applied,
            "perspective_corrected": self.perspective_corrected,
            "steps": self.steps,
            **self.metadata,
        }


def decode_image(image_bytes: bytes) -> "np.ndarray":
    array = np.frombuffer(image_bytes, dtype=np.uint8)
    image = cv2.imdecode(array, cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError("Could not decode image bytes")
    return image


def encode_image(image: "np.ndarray", ext: str = ".png") -> bytes:
    ok, buf = cv2.imencode(ext, image)
    if not ok:
        raise ValueError(f"Could not encode image as {ext}")
    return buf.tobytes()


def to_grayscale(image: "np.ndarray") -> "np.ndarray":
    if image.ndim == 2:
        return image
    return cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)


def _projection_score(binary: "np.ndarray", angle: float) -> float:
    """Sharpness of the horizontal projection profile at a given rotation.

    When text lines are level, each row is either dense ink or empty paper, so
    the row-sum profile has high variance. Skew smears ink across neighbouring
    rows and flattens it. Maximising this score therefore finds the angle that
    levels the lines.
    """
    h, w = binary.shape[:2]
    matrix = cv2.getRotationMatrix2D((w / 2.0, h / 2.0), angle, 1.0)
    rotated = cv2.warpAffine(
        binary, matrix, (w, h), flags=cv2.INTER_NEAREST, borderValue=0
    )
    profile = np.sum(rotated, axis=1, dtype=np.float64)
    # Variance of the first difference responds to line *edges*, which is a
    # sharper signal than the profile's own variance.
    return float(np.var(np.diff(profile)))


def estimate_skew_angle(
    gray: "np.ndarray", max_angle: float = 12.0, coarse_step: float = 1.0
) -> float:
    """Estimate page skew in degrees via projection-profile maximisation.

    A minimum-area-rectangle fit over all ink was tried first and measured 0.00
    degrees on a known 4-degree page: the rectangle is governed by the overall
    text block, not by line orientation, so it is blind to moderate skew. The
    projection profile keys on the text lines themselves, which is what skew
    actually rotates.

    Two passes - 1-degree sweep, then 0.1-degree refinement around the winner -
    keep this at ~35 warps per page rather than 240.
    """
    if gray.ndim != 2:
        gray = to_grayscale(gray)
    inverted = cv2.bitwise_not(gray)
    _, binary = cv2.threshold(inverted, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
    if cv2.countNonZero(binary) < 200:
        return 0.0

    # Downscale: skew is a global property and this makes the sweep ~16x cheaper.
    scale = 600.0 / max(binary.shape[1], 1)
    if scale < 1.0:
        binary = cv2.resize(
            binary, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA
        )
        _, binary = cv2.threshold(binary, 32, 255, cv2.THRESH_BINARY)

    coarse = np.arange(-max_angle, max_angle + coarse_step, coarse_step)
    scores = {a: _projection_score(binary, float(a)) for a in coarse}
    best = max(scores, key=scores.get)

    fine = np.arange(best - coarse_step, best + coarse_step + 0.1, 0.1)
    fine_scores = {a: _projection_score(binary, float(a)) for a in fine}
    best_fine = float(max(fine_scores, key=fine_scores.get))

    baseline = scores.get(0.0) or _projection_score(binary, 0.0)
    if baseline > 0 and fine_scores[max(fine_scores, key=fine_scores.get)] < baseline * 1.02:
        # No angle beat "leave it alone" by a meaningful margin.
        return 0.0
    if abs(best_fine) > max_angle:
        logger.debug("skew_estimate_discarded angle=%.2f", best_fine)
        return 0.0
    return round(best_fine, 2)


def correct_rotation(image: "np.ndarray", angle: Optional[float] = None) -> Tuple["np.ndarray", float]:
    """Deskew the page, expanding the canvas so no text is clipped."""
    gray = to_grayscale(image)
    if angle is None:
        angle = estimate_skew_angle(gray)
    if abs(angle) < 0.15:
        return image, 0.0

    h, w = image.shape[:2]
    center = (w / 2.0, h / 2.0)
    matrix = cv2.getRotationMatrix2D(center, angle, 1.0)
    cos, sin = abs(matrix[0, 0]), abs(matrix[0, 1])
    new_w = int(h * sin + w * cos)
    new_h = int(h * cos + w * sin)
    matrix[0, 2] += (new_w / 2.0) - center[0]
    matrix[1, 2] += (new_h / 2.0) - center[1]

    rotated = cv2.warpAffine(
        image, matrix, (new_w, new_h),
        flags=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_REPLICATE,
    )
    return rotated, float(angle)


def correct_perspective(image: "np.ndarray") -> Tuple["np.ndarray", bool]:
    """Flatten a photographed page back to a rectangle.

    Finds the largest four-sided contour that plausibly bounds the sheet and
    warps it to a rectangle. Declines to act unless the quad covers most of the
    frame, because a wrong warp destroys the page.
    """
    h, w = image.shape[:2]
    gray = to_grayscale(image)
    blurred = cv2.GaussianBlur(gray, (5, 5), 0)
    edged = cv2.Canny(blurred, 60, 180)
    edged = cv2.dilate(edged, np.ones((3, 3), np.uint8), iterations=1)

    contours, _ = cv2.findContours(edged, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return image, False

    frame_area = float(h * w)
    for contour in sorted(contours, key=cv2.contourArea, reverse=True)[:5]:
        area = cv2.contourArea(contour)
        if area < 0.45 * frame_area:
            break  # contours are sorted; nothing smaller will qualify either
        peri = cv2.arcLength(contour, True)
        approx = cv2.approxPolyDP(contour, 0.02 * peri, True)
        if len(approx) != 4:
            continue
        quad = _order_quad(approx.reshape(4, 2).astype("float32"))
        if area > 0.985 * frame_area:
            # The "page" is the whole frame: a flat scan, nothing to correct.
            return image, False
        dest_w, dest_h = _quad_dimensions(quad)
        if dest_w < 50 or dest_h < 50:
            continue
        matrix = cv2.getPerspectiveTransform(
            quad,
            np.array(
                [[0, 0], [dest_w - 1, 0], [dest_w - 1, dest_h - 1], [0, dest_h - 1]],
                dtype="float32",
            ),
        )
        warped = cv2.warpPerspective(image, matrix, (dest_w, dest_h))
        return warped, True

    return image, False


def _order_quad(pts: "np.ndarray") -> "np.ndarray":
    """Order 4 points as top-left, top-right, bottom-right, bottom-left."""
    ordered = np.zeros((4, 2), dtype="float32")
    s = pts.sum(axis=1)
    ordered[0] = pts[np.argmin(s)]
    ordered[2] = pts[np.argmax(s)]
    diff = np.diff(pts, axis=1)
    ordered[1] = pts[np.argmin(diff)]
    ordered[3] = pts[np.argmax(diff)]
    return ordered


def _quad_dimensions(quad: "np.ndarray") -> Tuple[int, int]:
    (tl, tr, br, bl) = quad
    width = max(np.linalg.norm(br - bl), np.linalg.norm(tr - tl))
    height = max(np.linalg.norm(tr - br), np.linalg.norm(tl - bl))
    return int(round(width)), int(round(height))


def remove_noise(gray: "np.ndarray") -> "np.ndarray":
    """Suppress scanner speckle without eating thin Devanagari strokes.

    Median blur at kernel 3 removes salt-and-pepper noise; anything larger
    starts erasing the matras (vowel marks) that distinguish letters.
    """
    return cv2.medianBlur(gray, 3)


def improve_contrast(gray: "np.ndarray") -> "np.ndarray":
    """CLAHE, which handles the uneven lighting typical of phone photos.

    Global histogram equalisation would blow out a page that is bright on one
    side and shadowed on the other, which is the normal case for a photographed
    answer book.
    """
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    return clahe.apply(gray)


def binarize(gray: "np.ndarray") -> "np.ndarray":
    """Adaptive threshold, tuned for ballpoint on ruled paper."""
    return cv2.adaptiveThreshold(
        gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 31, 15
    )


def preprocess_page(
    image_bytes: bytes,
    *,
    do_perspective: bool = True,
    do_rotation: bool = True,
    do_denoise: bool = True,
    do_contrast: bool = True,
    do_binarize: bool = False,
) -> PreprocessResult:
    """Run the full preprocessing chain over one page.

    Binarisation is off by default: modern vision-language OCR models read
    grayscale better than hard-thresholded bitmaps, which throw away the
    stroke-weight information that helps disambiguate similar Devanagari
    characters. It stays available for classical OCR engines that need it.
    """
    image = decode_image(image_bytes)
    original_shape = image.shape[:2]
    steps: List[str] = []
    rotation = 0.0
    perspective = False

    if do_perspective:
        image, perspective = correct_perspective(image)
        if perspective:
            steps.append("perspective_correction")

    if do_rotation:
        image, rotation = correct_rotation(image)
        if rotation:
            steps.append(f"rotation({rotation:.2f}deg)")

    gray = to_grayscale(image)
    steps.append("grayscale")

    if do_denoise:
        gray = remove_noise(gray)
        steps.append("denoise")

    if do_contrast:
        gray = improve_contrast(gray)
        steps.append("clahe_contrast")

    if do_binarize:
        gray = binarize(gray)
        steps.append("adaptive_threshold")

    return PreprocessResult(
        image=gray,
        rotation_applied=rotation,
        perspective_corrected=perspective,
        steps=steps,
        metadata={
            "original_height": int(original_shape[0]),
            "original_width": int(original_shape[1]),
            "output_height": int(gray.shape[0]),
            "output_width": int(gray.shape[1]),
        },
    )


def detect_text_regions(
    gray: "np.ndarray", *, min_area_ratio: float = 0.0004
) -> List[Dict[str, Any]]:
    """Locate candidate text lines/blocks (Phase 4, step 8).

    Dilates horizontally to merge characters into lines, then groups lines into
    blocks. The wide-but-short kernel is deliberate: Devanagari words connect
    along the shirorekha, so horizontal merging follows the script's own
    structure.

    Returns pixel-space boxes; the caller normalises them.
    """
    h, w = gray.shape[:2]
    if gray.ndim != 2:
        gray = to_grayscale(gray)

    _, binary = cv2.threshold(
        cv2.bitwise_not(gray), 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU
    )
    # Kernel width scales with page width so the result is DPI independent.
    # Sized to bridge inter-word gaps but NOT the margin gutter: a wider kernel
    # (2% of width, 2 iterations) was measured merging the margin question
    # number into the first line of its answer, which destroys the main
    # segmentation cue.
    kernel_w = max(int(w * 0.012), 7)
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (kernel_w, 3))
    merged = cv2.dilate(binary, kernel, iterations=1)

    contours, _ = cv2.findContours(merged, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    min_area = min_area_ratio * h * w
    boxes: List[Dict[str, Any]] = []
    for contour in contours:
        x, y, bw, bh = cv2.boundingRect(contour)
        if bw * bh < min_area or bh < 8:
            continue
        ink = float(np.count_nonzero(binary[y : y + bh, x : x + bw])) / float(max(bw * bh, 1))
        if ink < 0.01:
            continue
        boxes.append(
            {
                "x": int(x), "y": int(y), "width": int(bw), "height": int(bh),
                "ink_ratio": round(ink, 4),
                # A box in the left margin is where question numbers live.
                "is_margin": x < 0.12 * w and bw < 0.18 * w,
            }
        )

    boxes.sort(key=lambda b: (b["y"], b["x"]))
    return boxes


def detect_margin_labels(
    gray: "np.ndarray",
    *,
    margin_ratio: float = 0.14,
    min_area: int = 120,
) -> List[Dict[str, Any]]:
    """Locate question-number labels written in the left margin.

    Separate from :func:`detect_text_regions` on purpose. A question number is
    one or two glyphs - roughly 600 px at 150 dpi - which is far below the area
    threshold that keeps :func:`detect_text_regions` free of speckle. Running
    the body-text filter over the margin was measured dropping every question
    number on a clean page, which removes the main segmentation cue.

    Contours that overlap vertically are merged, so "1" and "." become one
    label rather than two.
    """
    if gray.ndim != 2:
        gray = to_grayscale(gray)
    h, w = gray.shape[:2]
    strip_width = max(int(w * margin_ratio), 40)

    _, binary = cv2.threshold(
        cv2.bitwise_not(gray), 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU
    )
    strip = binary[:, :strip_width]

    contours, _ = cv2.findContours(strip, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    raw: List[Tuple[int, int, int, int]] = []
    for contour in contours:
        x, y, bw, bh = cv2.boundingRect(contour)
        if bw * bh < min_area or bh < 6 or bh > 0.12 * h:
            continue
        raw.append((x, y, bw, bh))

    if not raw:
        return []

    raw.sort(key=lambda b: (b[1], b[0]))
    merged: List[List[int]] = []
    for x, y, bw, bh in raw:
        placed = False
        for box in merged:
            # Same text line if the vertical spans overlap substantially.
            overlap = min(box[1] + box[3], y + bh) - max(box[1], y)
            if overlap > 0.5 * min(box[3], bh):
                nx = min(box[0], x)
                ny = min(box[1], y)
                box[2] = max(box[0] + box[2], x + bw) - nx
                box[3] = max(box[1] + box[3], y + bh) - ny
                box[0], box[1] = nx, ny
                placed = True
                break
        if not placed:
            merged.append([x, y, bw, bh])

    return [
        {
            "x": b[0], "y": b[1], "width": b[2], "height": b[3],
            "is_margin": True,
            "kind": "question_number_candidate",
        }
        for b in merged
    ]


def detect_all_regions(gray: "np.ndarray") -> Dict[str, List[Dict[str, Any]]]:
    """Body text lines plus margin labels, in one call."""
    return {
        "body": detect_text_regions(gray),
        "margin": detect_margin_labels(gray),
    }
