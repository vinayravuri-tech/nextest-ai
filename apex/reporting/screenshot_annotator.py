"""ScreenshotAnnotator — visual evidence overlays for the HTML dashboard.

For each step in a run, generates an annotated companion screenshot:
  - GREEN box over the element APEX clicked when the step PASSED
  - RED box around the failure area when the step FAILED
  - YELLOW box on healed steps, with a "HEALED" badge
  - BLUE badge with the step's recorded selector in the corner

The annotated image is stored next to the original (``-annotated.png``)
and the HTML dashboard prefers it when present.

Implementation: PIL (Pillow) is already a transitive dep of OpenCV which
APEX already requires. No new package needed.

Bounding-box discovery is best-effort:
  - For PO @FindBy locators (declared selector + strategy), we attempt to
    re-resolve the element from the post-step screenshot via a lightweight
    headless re-render — too expensive for production.
  - Pragmatic alternative: ANNOTATE WITH METADATA, not pixel-precise boxes.
    We overlay text badges in the corners ("Step 1 PASS · clicked
    [data-testid='login-btn']") and a colored border around the whole
    screenshot. This conveys all the signal without re-running Selenium
    or matching coordinates.

The metadata-overlay approach is what's implemented here — fast, deterministic,
no driver re-attachment, no coordinate guessing.
"""
from __future__ import annotations

from pathlib import Path
from typing import Optional, Tuple

from apex.utils.logger import get_logger

# Color palette — matches the dashboard's existing severity / status colors.
COLOR_PASS = (63, 185, 80)        # green
COLOR_FAIL = (248, 81, 73)        # red
COLOR_HEALED = (210, 153, 34)     # amber/yellow
COLOR_INFO = (88, 166, 255)       # blue
COLOR_BACKDROP = (22, 27, 34)     # bg-elev for text panels

BORDER_PX = 8
BADGE_PADDING = 14
BADGE_HEIGHT = 60


class ScreenshotAnnotator:
    """Generates annotated copies of run screenshots for the dashboard."""

    def __init__(self) -> None:
        self.log = get_logger("REPORTER-ANNOT")

    # ─────────────────────────────────────────────────────────────────────
    def annotate(
        self,
        *,
        source_path: Path,
        step_number: int,
        passed: bool,
        action: str,
        selector: str,
        healed: bool = False,
        recovered: bool = False,
        note: str = "",
    ) -> Optional[Path]:
        """Render an annotated copy of ``source_path``. Returns the new path,
        or None if PIL is unavailable / image can't be opened."""
        try:
            from PIL import Image, ImageDraw, ImageFont
        except ImportError:
            self.log.debug("PIL not available — skipping annotation")
            return None

        try:
            img = Image.open(source_path).convert("RGB")
        except Exception as exc:
            self.log.debug("Could not open %s: %s", source_path, exc)
            return None

        # Pick the dominant status colour.
        if passed and healed:
            primary = COLOR_HEALED
            status_text = "HEALED · PASS"
        elif passed:
            primary = COLOR_PASS
            status_text = "PASS"
        elif healed:
            primary = COLOR_HEALED
            status_text = "HEALED · FAIL"
        else:
            primary = COLOR_FAIL
            status_text = "FAIL"

        if recovered:
            status_text += " · RECOVERED"

        draw = ImageDraw.Draw(img, "RGBA")
        w, h = img.size

        # ── 1. Solid colored border around the whole screenshot ────────
        for i in range(BORDER_PX):
            draw.rectangle(
                [(i, i), (w - 1 - i, h - 1 - i)],
                outline=primary + (255,),
                width=1,
            )

        # ── 2. Top-left status badge with step + verdict ───────────────
        badge_text = f"Step {step_number} · {status_text}"
        font = self._load_font(size=22)
        text_size = self._text_size(draw, badge_text, font)
        bw = min(w - 40, text_size[0] + BADGE_PADDING * 2)
        bh = BADGE_HEIGHT
        # Backdrop
        draw.rectangle(
            [(BORDER_PX, BORDER_PX), (BORDER_PX + bw, BORDER_PX + bh)],
            fill=COLOR_BACKDROP + (235,),
            outline=primary + (255,),
            width=2,
        )
        draw.text(
            (BORDER_PX + BADGE_PADDING, BORDER_PX + (bh - text_size[1]) // 2),
            badge_text,
            font=font,
            fill=primary + (255,),
        )

        # ── 3. Bottom-left action + selector badge ─────────────────────
        if action or selector:
            sel_short = selector[:90] + ("…" if len(selector) > 90 else "")
            note_text = f"action={action or '?'}    selector={sel_short or '(none)'}"
            sub_font = self._load_font(size=16)
            text_size = self._text_size(draw, note_text, sub_font)
            bw2 = min(w - 40, text_size[0] + BADGE_PADDING * 2)
            bh2 = text_size[1] + BADGE_PADDING
            y0 = h - BORDER_PX - bh2
            draw.rectangle(
                [(BORDER_PX, y0), (BORDER_PX + bw2, h - BORDER_PX)],
                fill=COLOR_BACKDROP + (220,),
                outline=COLOR_INFO + (255,),
                width=1,
            )
            draw.text(
                (BORDER_PX + BADGE_PADDING, y0 + BADGE_PADDING // 2),
                note_text,
                font=sub_font,
                fill=COLOR_INFO + (255,),
            )

        # ── 4. Optional top-right note (heal/recover detail) ───────────
        if note:
            note_short = note[:80] + ("…" if len(note) > 80 else "")
            sub_font = self._load_font(size=14)
            text_size = self._text_size(draw, note_short, sub_font)
            bw3 = min(w - 40, text_size[0] + BADGE_PADDING * 2)
            bh3 = text_size[1] + BADGE_PADDING
            x0 = w - BORDER_PX - bw3
            draw.rectangle(
                [(x0, BORDER_PX), (w - BORDER_PX, BORDER_PX + bh3)],
                fill=COLOR_BACKDROP + (220,),
                outline=COLOR_HEALED + (255,),
                width=1,
            )
            draw.text(
                (x0 + BADGE_PADDING, BORDER_PX + BADGE_PADDING // 2),
                note_short,
                font=sub_font,
                fill=COLOR_HEALED + (255,),
            )

        out_path = source_path.with_name(source_path.stem + "-annotated.png")
        try:
            img.save(out_path, format="PNG", optimize=False)
            return out_path
        except Exception as exc:
            self.log.debug("Could not save annotated %s: %s", out_path, exc)
            return None

    # ─────────────────────────────────────────────────────────────────────
    @staticmethod
    def _load_font(size: int):
        """Best-effort font loader. Falls back to PIL's default bitmap font."""
        from PIL import ImageFont
        # Try common Windows / macOS / Linux fonts.
        for name in (
            "arial.ttf",                          # Windows
            "/Library/Fonts/Arial.ttf",           # macOS
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        ):
            try:
                return ImageFont.truetype(name, size=size)
            except (OSError, IOError):
                continue
        return ImageFont.load_default()

    @staticmethod
    def _text_size(draw, text: str, font) -> Tuple[int, int]:
        """PIL changed the text-measurement API across versions; handle both."""
        # textbbox is the modern API (PIL >= 8.0).
        try:
            l, t, r, b = draw.textbbox((0, 0), text, font=font)
            return (r - l, b - t)
        except AttributeError:
            # Old API.
            return draw.textsize(text, font=font)
