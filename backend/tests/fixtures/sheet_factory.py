"""Synthetic Hindi answer-sheet generator for tests.

These are machine-rendered pages, not real handwriting, so they test the
*pipeline* (rasterisation, deskew, region detection, segmentation, mapping),
not recognition accuracy. Measuring accuracy needs real scanned scripts; see
docs/10-LIMITATIONS.md.
"""
from __future__ import annotations

import os
from typing import List, Optional, Sequence, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFont

_FONT_CANDIDATES = (
    "/System/Library/Fonts/Supplemental/Devanagari Sangam MN.ttc",
    "/System/Library/Fonts/Supplemental/DevanagariMT.ttc",
    "/System/Library/Fonts/Supplemental/ITFDevanagari.ttc",
    "/usr/share/fonts/truetype/lohit-devanagari/Lohit-Devanagari.ttf",
    "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Regular.ttf",
)

SAMPLE_ANSWERS: Sequence[Tuple[str, List[str]]] = (
    (
        "1",
        [
            "समाजीकरण वह सामाजिक प्रक्रिया है जिसके द्वारा",
            "व्यक्ति अपने समाज की संस्कृति, मूल्यों तथा",
            "व्यवहार के तरीकों को सीखता है। यह जीवन भर",
            "चलने वाली प्रक्रिया है।",
            "उदाहरण - परिवार बालक की प्रथम पाठशाला है।",
        ],
    ),
    (
        "2",
        [
            "अभिप्रेरणा (motivation) वह आंतरिक शक्ति है जो",
            "व्यक्ति के व्यवहार को दिशा देती है। मैस्लो ने",
            "आवश्यकताओं का पदानुक्रम प्रस्तुत किया।",
        ],
    ),
    (
        "3",
        [
            "संदर्भ समूह वह समूह है जिससे तुलना करके",
            "व्यक्ति अपने व्यवहार का मूल्यांकन करता है।",
        ],
    ),
)


def find_devanagari_font(size: int = 30) -> Optional["ImageFont.FreeTypeFont"]:
    for path in _FONT_CANDIDATES:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size)
            except OSError:
                continue
    return None


def render_answer_page(
    *,
    answers: Sequence[Tuple[str, List[str]]] = SAMPLE_ANSWERS,
    width: int = 1240,
    height: int = 1754,            # A4 at 150 dpi
    skew_degrees: float = 0.0,
    noise_level: float = 0.0,
    roll_number: str = "SOC2026014",
) -> bytes:
    """Render a page that looks structurally like a real answer script."""
    font = find_devanagari_font(30)
    small = find_devanagari_font(22)
    if font is None:
        # Fall back to the bitmap font; Latin-only but still exercises layout.
        font = ImageFont.load_default()
        small = ImageFont.load_default()

    image = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(image)

    # Faint ruled lines, as on real answer books.
    for y in range(240, height - 60, 46):
        draw.line([(90, y), (width - 70, y)], fill=(222, 228, 238), width=1)
    draw.line([(110, 150), (110, height - 60)], fill=(228, 200, 200), width=2)

    draw.text((90, 60), f"Roll No: {roll_number}", fill=(20, 20, 20), font=small)
    draw.text((90, 95), "Subject: Sociology / Semester 3", fill=(20, 20, 20), font=small)

    y = 250
    for number, lines in answers:
        # Question number in the left margin - the segmentation cue.
        draw.text((60, y), f"{number}.", fill=(10, 10, 60), font=font)
        for line in lines:
            draw.text((130, y), line, fill=(15, 15, 40), font=font)
            y += 46
        y += 40

    array = np.array(image)

    if noise_level > 0:
        rng = np.random.default_rng(1234)
        noise = rng.normal(0, noise_level * 255, array.shape)
        array = np.clip(array.astype(np.float32) + noise, 0, 255).astype(np.uint8)

    result = Image.fromarray(array)
    if skew_degrees:
        result = result.rotate(skew_degrees, resample=Image.BICUBIC,
                               expand=True, fillcolor=(255, 255, 255))

    import io

    buf = io.BytesIO()
    result.save(buf, format="PNG")
    return buf.getvalue()


def render_pdf(pages: int = 2, **kwargs) -> bytes:
    """Multi-page PDF answer script."""
    import io

    images = []
    for i in range(pages):
        page_answers = [SAMPLE_ANSWERS[i % len(SAMPLE_ANSWERS)]]
        png = render_answer_page(answers=page_answers, **kwargs)
        images.append(Image.open(io.BytesIO(png)).convert("RGB"))
    buf = io.BytesIO()
    images[0].save(buf, format="PDF", save_all=True, append_images=images[1:])
    return buf.getvalue()
