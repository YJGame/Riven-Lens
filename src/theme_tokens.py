"""Zero-dependency WCAG 2.1 color contrast & theme auto-healing engine.

Works across all 7 built-in themes (including default `paper_brutal`) and arbitrary
user-chosen 4-slot custom HEX palettes (`bg`, `border`, `accent`, `text`).
Never mutates persisted user HEX values; instead computes safe runtime Design Tokens
(L0/L1/L2 luminance ladder, readable text/accent/border, and semantic status colors).
"""

from __future__ import annotations

import colorsys
import re
from typing import Any, Dict, List, Optional, Tuple

_HEX6_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")
_HEX3_RE = re.compile(r"^#[0-9A-Fa-f]{3}$")


def _normalize_hex(value: Any, fallback: str) -> str:
    s = str(value or "").strip()
    if s and not s.startswith("#") and len(s) in (3, 6):
        s = "#" + s
    if _HEX3_RE.match(s):
        s = "#" + "".join(ch * 2 for ch in s[1:])
    if _HEX6_RE.match(s):
        return s.upper()
    return fallback.upper()


def _hex_to_rgb(hex_color: str, fallback: str = "#000000") -> Tuple[int, int, int]:
    h = _normalize_hex(hex_color, fallback)
    return int(h[1:3], 16), int(h[3:5], 16), int(h[5:7], 16)


def _rgb_to_hex(r: int, g: int, b: int) -> str:
    cr = max(0, min(255, int(round(r))))
    cg = max(0, min(255, int(round(g))))
    cb = max(0, min(255, int(round(b))))
    return f"#{cr:02X}{cg:02X}{cb:02X}"


def relative_luminance(hex_color: str) -> float:
    """Return WCAG 2.1 relative luminance in `[0.0, 1.0]` for a `#RRGGBB` color."""
    r, g, b = _hex_to_rgb(hex_color)

    def _linearize(channel: int) -> float:
        s = channel / 255.0
        return s / 12.92 if s <= 0.04045 else ((s + 0.055) / 1.055) ** 2.4

    return 0.2126 * _linearize(r) + 0.7152 * _linearize(g) + 0.0722 * _linearize(b)


def contrast_ratio(hex_a: str, hex_b: str) -> float:
    """Return WCAG 2.1 contrast ratio in `[1.0, 21.0]` between two HEX colors."""
    la = relative_luminance(hex_a)
    lb = relative_luminance(hex_b)
    hi, lo = (la, lb) if la >= lb else (lb, la)
    return (hi + 0.05) / (lo + 0.05)


def blend_hex(hex_a: str, hex_b: str, ratio: float) -> str:
    """Linearly interpolate between `hex_a` (ratio=0) and `hex_b` (ratio=1)."""
    t = max(0.0, min(1.0, float(ratio)))
    r1, g1, b1 = _hex_to_rgb(hex_a)
    r2, g2, b2 = _hex_to_rgb(hex_b)
    return _rgb_to_hex(
        r1 * (1.0 - t) + r2 * t,
        g1 * (1.0 - t) + g2 * t,
        b1 * (1.0 - t) + b2 * t,
    )


def adjust_lightness(hex_color: str, delta: float) -> str:
    """Shift HSL lightness of `hex_color` by `delta` (`-1.0 .. +1.0`), preserving hue."""
    r, g, b = _hex_to_rgb(hex_color)
    h, l, s = colorsys.rgb_to_hls(r / 255.0, g / 255.0, b / 255.0)
    new_l = max(0.0, min(1.0, l + float(delta)))
    nr, ng, nb = colorsys.hls_to_rgb(h, new_l, s)
    return _rgb_to_hex(nr * 255.0, ng * 255.0, nb * 255.0)


def _meets_min_contrast(fg: str, surfaces: Tuple[str, ...], target: float) -> bool:
    return all(contrast_ratio(fg, s) >= target for s in surfaces)


def _heal_foreground(
    color: str,
    surfaces: Tuple[str, ...],
    *,
    is_light_bg: bool,
    min_ratio: float,
    fallback_light_bg: str,
    fallback_dark_bg: str,
) -> Tuple[str, bool]:
    """Auto-heal a foreground color so it meets `min_ratio` against all `surfaces`."""
    if _meets_min_contrast(color, surfaces, min_ratio):
        return color, False

    fallback = fallback_light_bg if is_light_bg else fallback_dark_bg
    extreme = "#000000" if is_light_bg else "#FFFFFF"

    # If virtually identical to the primary background, jump straight to high-contrast fallback
    if contrast_ratio(color, surfaces[0]) < 1.15:
        if _meets_min_contrast(fallback, surfaces, min_ratio):
            return fallback, True
        return extreme, True

    # Phase 1: Preserve hue by stepping HSL lightness away from background luminance
    sign = -1.0 if is_light_bg else 1.0
    for step_idx in range(1, 21):
        cand = adjust_lightness(color, sign * (step_idx * 0.04))
        if _meets_min_contrast(cand, surfaces, min_ratio):
            return cand, True

    # Phase 2: Blend progressively toward safe fallback
    for step_idx in range(1, 21):
        cand = blend_hex(color, fallback, step_idx * 0.05)
        if _meets_min_contrast(cand, surfaces, min_ratio):
            return cand, True

    if _meets_min_contrast(fallback, surfaces, min_ratio):
        return fallback, True

    # Phase 3: Mid-gray backgrounds where even #181818/#F3F4F6 is slightly shy -> pick best extreme
    cand_black = "#000000"
    cand_white = "#FFFFFF"
    min_black = min(contrast_ratio(cand_black, s) for s in surfaces)
    min_white = min(contrast_ratio(cand_white, s) for s in surfaces)
    return (cand_black if min_black >= min_white else cand_white), True


def _heal_border(border: str, bg: str, *, is_light_bg: bool, min_ratio: float = 1.35) -> Tuple[str, bool]:
    """Ensure border has visible contrast (`>= 1.35`) against `bg`."""
    if contrast_ratio(border, bg) >= min_ratio:
        return border, False
    target = "#181818" if is_light_bg else "#FFFFFF"
    aim = max(min_ratio, 1.45)
    for step_idx in range(1, 26):
        cand = blend_hex(border, target, step_idx * 0.04)
        if contrast_ratio(cand, bg) >= aim:
            return cand, True
    return target, True


def _derive_muted_text(healed_text: str, surfaces: Tuple[str, ...], *, min_ratio: float = 3.0) -> str:
    """Derive secondary muted text with guaranteed `>= 3.0` contrast against canvas & card."""
    bg = surfaces[0]
    for mix in (0.38, 0.32, 0.26, 0.20, 0.14, 0.08, 0.0):
        cand = blend_hex(healed_text, bg, mix)
        if _meets_min_contrast(cand, surfaces, min_ratio):
            return cand
    return healed_text


def resolve_safe_theme_tokens(
    bg: str,
    border: str,
    accent: str,
    text: str,
    *,
    preset: Optional[str] = None,
) -> Dict[str, Any]:
    """Compute WCAG-healed semantic Design Tokens and L0/L1/L2 surfaces from 4 raw HEX slots.

    Never mutates the caller's saved settings; returns a fresh dict with:
      - L0/L1/L2 surfaces: `bg`, `bg_canvas`, `bg_card`, `bg_elevated`
      - Healed borders: `border`, `border_card`, `border_elevated`
      - Healed text & accents: `text`, `text_muted`, `accent`, `accent_text`, `accent_fg`
      - Semantic status colors: `warning_text`, `info_text`, `success_text`, `danger_text`
      - Flags: `is_light`, `is_paper_brutal`, `healed`, `healed_fields`
    """
    raw_bg = _normalize_hex(bg, "#F7F3EC")
    raw_border = _normalize_hex(border, "#181818")
    raw_accent = _normalize_hex(accent, "#D62828")
    raw_text = _normalize_hex(text, "#181818")

    bg_lum = relative_luminance(raw_bg)
    is_light = bg_lum > 0.45
    is_brutal = (
        str(preset or "").strip() == "paper_brutal"
        or (raw_bg == "#F7F3EC" and raw_accent == "#D62828" and raw_text == "#181818")
    )

    # --- L0 / L1 / L2 Luminance Ladder ---
    bg_canvas = raw_bg
    if is_brutal:
        bg_card = "#FFFFFF"
        bg_elevated = "#FBF8F3"
    elif is_light:
        # Pure white canvas steps slightly darker for L1 card separation; warm/tinted light lifts toward white
        bg_card = blend_hex(raw_bg, "#000000", 0.03) if bg_lum >= 0.94 else blend_hex(raw_bg, "#FFFFFF", 0.65)
        bg_elevated = blend_hex(raw_bg, "#000000", 0.055)
    else:
        bg_card = blend_hex(raw_bg, "#FFFFFF", 0.07)
        bg_elevated = blend_hex(raw_bg, "#FFFFFF", 0.12)

    surfaces = (bg_canvas, bg_card)
    healed_fields: List[str] = []

    # --- Rule 1: Primary text self-healing (contrast >= 4.5) ---
    safe_text, text_healed = _heal_foreground(
        raw_text,
        surfaces,
        is_light_bg=is_light,
        min_ratio=4.5,
        fallback_light_bg="#181818",
        fallback_dark_bg="#F3F4F6",
    )
    if text_healed:
        healed_fields.append("text")

    # --- Rule 2: Border self-healing (contrast >= 1.35) ---
    safe_border, border_healed = _heal_border(raw_border, bg_canvas, is_light_bg=is_light, min_ratio=1.35)
    if border_healed:
        healed_fields.append("border")

    # --- Rule 3: Accent self-healing (`accent_text >= 3.2` + `accent_fg` best contrast) ---
    safe_accent_text, accent_healed = _heal_foreground(
        raw_accent,
        surfaces,
        is_light_bg=is_light,
        min_ratio=3.2,
        fallback_light_bg="#181818",
        fallback_dark_bg="#F3F4F6",
    )
    if accent_healed:
        healed_fields.append("accent_text")

    accent_fg = (
        "#FFFFFF"
        if contrast_ratio("#FFFFFF", raw_accent) >= contrast_ratio("#181818", raw_accent)
        else "#181818"
    )

    # --- Rule 4: Muted text (>= 3.0) & Semantic status colors (>= 3.2) ---
    text_muted = _derive_muted_text(safe_text, surfaces, min_ratio=3.0)

    warning_base = "#B45309" if is_light else "#FBBF24"
    info_base = "#1D4ED8" if is_light else "#60A5FA"
    success_base = "#15803D" if is_light else "#4ADE80"
    danger_base = "#B91C1C" if is_light else "#F87171"

    warning_text, _ = _heal_foreground(
        warning_base, surfaces, is_light_bg=is_light, min_ratio=3.2,
        fallback_light_bg="#181818", fallback_dark_bg="#F3F4F6",
    )
    info_text, _ = _heal_foreground(
        info_base, surfaces, is_light_bg=is_light, min_ratio=3.2,
        fallback_light_bg="#181818", fallback_dark_bg="#F3F4F6",
    )
    success_text, _ = _heal_foreground(
        success_base, surfaces, is_light_bg=is_light, min_ratio=3.2,
        fallback_light_bg="#181818", fallback_dark_bg="#F3F4F6",
    )
    danger_text, _ = _heal_foreground(
        danger_base, surfaces, is_light_bg=is_light, min_ratio=3.2,
        fallback_light_bg="#181818", fallback_dark_bg="#F3F4F6",
    )

    border_card = "#181818" if is_brutal else (
        safe_border if border_healed else ("rgba(0, 0, 0, 0.14)" if is_light else "rgba(255, 255, 255, 0.14)")
    )
    border_elevated = "#181818" if is_brutal else (
        safe_border if border_healed else ("rgba(0, 0, 0, 0.20)" if is_light else "rgba(255, 255, 255, 0.20)")
    )

    return {
        "bg": bg_canvas,
        "bg_canvas": bg_canvas,
        "bg_card": bg_card,
        "bg_elevated": bg_elevated,
        "border": safe_border,
        "border_card": border_card,
        "border_elevated": border_elevated,
        "accent": raw_accent,
        "accent_text": safe_accent_text,
        "accent_fg": accent_fg,
        "text": safe_text,
        "text_muted": text_muted,
        "warning_text": warning_text,
        "info_text": info_text,
        "success_text": success_text,
        "danger_text": danger_text,
        "is_light": is_light,
        "is_paper_brutal": is_brutal,
        "healed": bool(healed_fields),
        "healed_fields": healed_fields,
    }


def resolve_safe_theme_tokens_from_colors(
    colors: Optional[Dict[str, Any]],
    *,
    preset: Optional[str] = None,
) -> Dict[str, Any]:
    """Convenience wrapper accepting a `{bg, border, accent, text}` dict."""
    c = colors if isinstance(colors, dict) else {}
    return resolve_safe_theme_tokens(
        bg=str(c.get("bg") or "#F7F3EC"),
        border=str(c.get("border") or "#181818"),
        accent=str(c.get("accent") or "#D62828"),
        text=str(c.get("text") or "#181818"),
        preset=preset,
    )
