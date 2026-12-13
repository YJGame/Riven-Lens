"""One-off maintenance script to fetch static Wiki Text Icons (32x32) and populate Wiki image URLs.

Actions:
  1. Fetches 20 high-frequency fixed Text Icons from `https://wiki.warframe.com/w/Text_Icons`
     (via `https://wiki.warframe.com/api.php`) and Warframe.market relic assets, normalizes each
     to a 32x32 transparent PNG, and saves them under `data/icons/` (total < 200KB):
       - Currencies & Consumables (8): platinum, ducats, credits, aya, steel_essence,
         forma, orokin_catalyst, orokin_reactor
       - Relic Eras (6): lith_relic, meso_relic, neo_relic, axi_relic, requiem_relic, omnia_relic
       - Item Categories (6): warframe, weapon, mod, arcane, cosmetic, resource
  2. Batch-queries `https://wiki.warframe.com/api.php` (`pageimages`, 128px) for all entries
     in `data/resources_wiki.json` and writes back `image_url`.
  3. Optionally (`--sync-wm-thumbs`) refreshes `thumb` paths in `data/wm_items_dict.json`
     and `data/prime_prices.json` from `https://api.warframe.market/v2/items`.
"""

from __future__ import annotations

import argparse
import io
import json
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

WIKI_API_URL = "https://wiki.warframe.com/api.php"
USER_AGENT = "WarframeRivenOverlay/3.0 (https://github.com/YJGame/Riven-Lens)"
ICON_SIZE = 32

# (output_filename, sources_to_try, local_fallback_under_assets)
# Source prefixes:
#   - `wiki_tag:<TAG>` -> directly parses `https://wiki.warframe.com/w/Text_Icons` table for `<TAG>`
#   - `File:...` or Wiki page title -> query `wiki.warframe.com/api.php`
STATIC_ICON_SPECS: List[Tuple[str, Tuple[str, ...], Optional[str]]] = [
    # 17 exact Wiki Text_Icons <TAG> entries (Phase 1.7)
    ("arcane.png", ("wiki_tag:ENHANCER", "File:IconEnhancer(xWhite).png", "File:IconEnhancer.png"), None),
    ("warframe.png", ("wiki_tag:CATEGORY_WARFRAME", "File:IconCategoryWarframe(xWhite).png"), None),
    ("sentinel.png", ("wiki_tag:SENTINEL", "File:IconSentinel(xWhite).png"), None),
    ("archwing.png", ("wiki_tag:ARCHWING", "File:IconArchwing(xWhite).png"), None),
    ("rifle.png", ("wiki_tag:CATEGORY_RIFLE", "File:IconCategoryRifle(xWhite).png"), None),
    ("shotgun.png", ("wiki_tag:CATEGORY_SHOTGUN", "File:IconCategoryShotgun(xWhite).png"), None),
    ("bow.png", ("wiki_tag:CATEGORY_BOW", "File:IconCategoryBow(xWhite).png"), None),
    ("pistol.png", ("wiki_tag:CATEGORY_PISTOL", "File:IconCategoryPistol(xWhite).png"), None),
    ("melee.png", ("wiki_tag:CATEGORY_MELEE", "File:IconCategoryMelee(xWhite).png"), None),
    ("modular.png", ("wiki_tag:CATEGORY_MODULAR", "File:IconCategoryModular(xWhite).png"), None),
    ("amp.png", ("wiki_tag:CATEGORY_AMP", "File:IconCategoryAmp(xWhite).png"), None),
    ("operator.png", ("wiki_tag:CATEGORY_OPERATOR", "File:IconCategoryOperator(xWhite).png"), None),
    ("relic_lith.png", ("wiki_tag:PROJECTION_T1", "File:IconProjectionT1(xWhite).png", "File:IconProjectionT1.png"), None),
    ("relic_meso.png", ("wiki_tag:PROJECTION_T2", "File:IconProjectionT2(xWhite).png", "File:IconProjectionT2.png"), None),
    ("relic_neo.png", ("wiki_tag:PROJECTION_T3", "File:IconProjectionT3(xWhite).png", "File:IconProjectionT3.png"), None),
    ("relic_axi.png", ("wiki_tag:PROJECTION_T4", "File:IconProjectionT4(xWhite).png", "File:IconProjectionT4.png"), None),
    ("relic_requiem.png", ("wiki_tag:PROJECTION_IMMORTAL", "File:IconProjectionImmortal(xWhite).png"), None),
    # Currencies, consumables & general categories (12)
    ("platinum.png", ("File:PlatinumLarge.png", "Platinum"), "assets/icons/platinum.png"),
    ("ducats.png", ("File:OrokinDucats.png", "Orokin Ducats"), "assets/icons/ducats.png"),
    ("credits.png", ("File:Credits.png", "File:IconCredits.png", "Credits"), "assets/icons/worldstate/credits.png"),
    ("aya.png", ("File:Aya.png", "Aya"), None),
    ("steel_essence.png", ("Steel Essence", "File:SteelEssence.png"), "assets/icons/worldstate/steel_essence.png"),
    ("forma.png", ("Forma", "File:Forma2.png"), "assets/icons/worldstate/forma.png"),
    ("orokin_catalyst.png", ("Orokin Catalyst", "File:OrokinCatalyst64.png"), "assets/icons/worldstate/catalyst.png"),
    ("orokin_reactor.png", ("Orokin Reactor", "File:OrokinReactor64.png"), "assets/icons/worldstate/reactor.png"),
    ("mod.png", ("File:IconModDuplicates(xWhite).png", "File:IconModSelector.png"), None),
    ("cosmetic.png", ("File:IconBundle(xWhite).png", "File:IconDuviriHiddenChest(xWhite).png"), None),
    ("loot.png", ("wiki_tag:MISSION_MARKER_LOOT", "File:IconMissionMarkerLoot(xWhite).png", "File:IconMissionMarkerLoot.png"), None),
    ("default.png", ("File:IconStatBaseDiamond(xWhite).png", "File:IconStatBaseDiamond.png"), None),
]


def _http_get(url: str, timeout: int = 18) -> bytes:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "*/*",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def _http_get_json(url: str, timeout: int = 18) -> Dict[str, Any]:
    return json.loads(_http_get(url, timeout=timeout).decode("utf-8"))


def _ensure_dark_theme_legible(im: Any) -> Any:
    """Invert near-black monochrome icons to bright white and gently lift dark icons for dark themes."""
    from PIL import ImageEnhance

    px = [c for c in im.getdata() if c[3] > 30]
    if not px:
        return im
    avg_lum = sum(0.299 * r + 0.587 * g + 0.114 * b for r, g, b, _ in px) / len(px)
    if avg_lum < 35.0:
        # Pure/near-black silhouette -> invert RGB to crisp white while keeping alpha intact
        r, g, b, a = im.split()
        r = r.point(lambda v: 255 - v)
        g = g.point(lambda v: 255 - v)
        b = b.point(lambda v: 255 - v)
        from PIL import Image

        return Image.merge("RGBA", (r, g, b, a))
    if avg_lum < 85.0:
        # Gently lift dark colored icons (e.g. Requiem / Vanguard relics) so they pop on dark themes
        r, g, b, a = im.split()
        from PIL import Image

        rgb = Image.merge("RGB", (r, g, b))
        rgb = ImageEnhance.Brightness(rgb).enhance(1.35)
        rgb = ImageEnhance.Contrast(rgb).enhance(1.12)
        nr, ng, nb = rgb.split()
        return Image.merge("RGBA", (nr, ng, nb, a))
    return im


def _resize_to_square_png(raw_bytes: bytes, size: int = ICON_SIZE) -> bytes:
    """Resize arbitrary image bytes into a centered `size x size` transparent PNG."""
    try:
        from PIL import Image

        with Image.open(io.BytesIO(raw_bytes)) as im:
            im = im.convert("RGBA")
            im = _ensure_dark_theme_legible(im)
            im.thumbnail((size, size), Image.Resampling.LANCZOS)
            canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
            ox = (size - im.width) // 2
            oy = (size - im.height) // 2
            canvas.paste(im, (ox, oy), im)
            out = io.BytesIO()
            canvas.save(out, format="PNG", optimize=True)
            return out.getvalue()
    except ImportError:
        from PyQt6.QtCore import QBuffer, QByteArray, QIODevice, Qt
        from PyQt6.QtGui import QImage, QPainter

        img = QImage()
        if not img.loadFromData(raw_bytes) or img.isNull():
            raise ValueError("Failed to decode image bytes")
        img = img.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
        scaled = img.scaled(
            size,
            size,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        canvas = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
        canvas.fill(Qt.GlobalColor.transparent)
        painter = QPainter(canvas)
        try:
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            painter.drawImage((size - scaled.width()) // 2, (size - scaled.height()) // 2, scaled)
        finally:
            painter.end()
        ba = QByteArray()
        buf = QBuffer(ba)
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        try:
            canvas.save(buf, "PNG")
        finally:
            buf.close()
        return bytes(ba.data())


def _query_wiki_image_url(title: str, thumb_size: int = 128) -> str:
    """Resolve either a `File:...` imageinfo URL or a page's `pageimages` thumbnail URL."""
    t = title.strip()
    if not t:
        return ""
    if t.lower().startswith("file:"):
        params = urllib.parse.urlencode(
            {
                "action": "query",
                "prop": "imageinfo",
                "iiprop": "url",
                "iiurlwidth": str(thumb_size),
                "redirects": "1",
                "format": "json",
                "titles": t,
            }
        )
        data = _http_get_json(f"{WIKI_API_URL}?{params}")
        pages = ((data.get("query") or {}).get("pages") or {})
        for page in pages.values():
            if not isinstance(page, dict):
                continue
            for ii in page.get("imageinfo") or []:
                if not isinstance(ii, dict):
                    continue
                url = str(ii.get("thumburl") or ii.get("url") or "").strip()
                if url.startswith("http"):
                    return url
        return ""

    params = urllib.parse.urlencode(
        {
            "action": "query",
            "prop": "pageimages",
            "piprop": "thumbnail",
            "pithumbsize": str(thumb_size),
            "redirects": "1",
            "format": "json",
            "titles": t,
        }
    )
    data = _http_get_json(f"{WIKI_API_URL}?{params}")
    pages = ((data.get("query") or {}).get("pages") or {})
    for page in pages.values():
        if not isinstance(page, dict):
            continue
        thumb = page.get("thumbnail")
        if isinstance(thumb, dict):
            src = str(thumb.get("source") or "").strip()
            if src.startswith("http"):
                return src
    return ""


def _load_wm_slug_thumb_map() -> Dict[str, str]:
    mapping: Dict[str, str] = {}
    wm_path = PROJECT_ROOT / "data" / "wm_items_dict.json"
    if wm_path.is_file():
        try:
            raw = json.loads(wm_path.read_text(encoding="utf-8"))
            for row in raw.get("items") or []:
                if isinstance(row, list) and len(row) >= 6 and row[5]:
                    mapping[str(row[1]).strip().lower()] = str(row[5]).strip().lstrip("/")
        except Exception:
            pass
    return mapping


def _parse_wiki_text_icons_tag_map() -> Dict[str, List[str]]:
    """Directly parse `https://wiki.warframe.com/w/Text_Icons` wikitext table for `<TAG>` -> File candidates."""
    import re

    mapping: Dict[str, List[str]] = {}
    try:
        params = urllib.parse.urlencode(
            {"action": "parse", "page": "Text_Icons", "prop": "wikitext", "format": "json"}
        )
        data = _http_get_json(f"{WIKI_API_URL}?{params}", timeout=20)
        wt = str(((data.get("parse") or {}).get("wikitext") or {}).get("*") or "")
        for line in wt.splitlines():
            m_tag = re.search(r"<code><([A-Z0-9_]+)></code>", line)
            if not m_tag:
                continue
            tag = m_tag.group(1)
            cands: List[str] = []
            m_auto = re.search(r"\{\{AutoInvertImage\|[^|]*\|([^|}\]]+\.png)", line, flags=re.IGNORECASE)
            if m_auto:
                fname = m_auto.group(1).strip()
                if "(xWhite)" not in fname and fname.lower().endswith(".png"):
                    cands.append(f"File:{fname[:-4]}(xWhite).png")
                cands.append(f"File:{fname}")
            m_file = re.search(r"\[\[File:([^|\]]+\.png)", line, flags=re.IGNORECASE)
            if m_file:
                fname = m_file.group(1).strip()
                if f"File:{fname}" not in cands:
                    cands.append(f"File:{fname}")
            if cands:
                mapping[tag] = cands
    except Exception:
        pass
    return mapping


def fetch_static_icons(output_dir: Path) -> Tuple[int, List[str]]:
    """Fetch and normalize all static Text Icons (32x32) into `data/icons/`."""
    output_dir.mkdir(parents=True, exist_ok=True)
    ok_count = 0
    failed: List[str] = []
    wm_thumbs = _load_wm_slug_thumb_map()
    wiki_tag_map = _parse_wiki_text_icons_tag_map()

    for filename, titles, local_fallback in STATIC_ICON_SPECS:
        dest = output_dir / filename
        raw_bytes: Optional[bytes] = None
        source_used = ""

        # Expand `wiki_tag:<TAG>` into concrete File:... candidates from Text_Icons page
        expanded: List[str] = []
        for t in titles:
            if t.startswith("wiki_tag:"):
                tag_name = t.split(":", 1)[1].strip().upper()
                expanded.extend(wiki_tag_map.get(tag_name, []))
            else:
                expanded.append(t)

        for title in expanded:
            try:
                if title.startswith("wm_slug:"):
                    slug = title.split(":", 1)[1].strip().lower()
                    th = wm_thumbs.get(slug, "")
                    if th:
                        url = f"https://warframe.market/static/assets/{th}"
                        raw_bytes = _http_get(url)
                        if raw_bytes:
                            source_used = f"wm:{slug}"
                            break
                    continue
                url = _query_wiki_image_url(title, thumb_size=128)
                if url:
                    raw_bytes = _http_get(url)
                    if raw_bytes:
                        source_used = f"wiki:{title}"
                        break
            except Exception:
                continue

        if raw_bytes is None and local_fallback:
            fb_path = PROJECT_ROOT / local_fallback
            if fb_path.is_file():
                raw_bytes = fb_path.read_bytes()
                source_used = f"local:{local_fallback}"

        if raw_bytes:
            try:
                png48 = _resize_to_square_png(raw_bytes, size=ICON_SIZE)
                dest.write_bytes(png48)
                ok_count += 1
                print(f"  [OK] {filename} <- {source_used} ({len(png48)} bytes)")
            except Exception as exc:
                failed.append(f"{filename} ({exc})")
                print(f"  [FAIL] {filename}: {exc}")
        else:
            failed.append(filename)
            print(f"  [FAIL] {filename}: no source found")
        time.sleep(0.1)

    return ok_count, failed


def _wiki_title_from_entry(entry: Dict[str, Any]) -> str:
    wiki_url = str(entry.get("wiki_url") or "").strip()
    if "/w/" in wiki_url:
        tail = wiki_url.split("/w/", 1)[1].split("#", 1)[0].split("?", 1)[0]
        decoded = urllib.parse.unquote(tail).replace("_", " ").strip()
        if decoded:
            return decoded
    return str(entry.get("name_en") or "").strip()


def batch_query_wiki_pageimages(titles: Sequence[str], thumb_size: int = 128) -> Dict[str, str]:
    """Batch-query Wiki pageimages in chunks of 40 titles and map original title -> thumbnail URL."""
    result: Dict[str, str] = {}
    unique_titles = [t for t in dict.fromkeys(t.strip() for t in titles if t.strip())]

    chunk_size = 40
    for i in range(0, len(unique_titles), chunk_size):
        chunk = unique_titles[i : i + chunk_size]
        params = urllib.parse.urlencode(
            {
                "action": "query",
                "prop": "pageimages",
                "piprop": "thumbnail",
                "pithumbsize": str(thumb_size),
                "redirects": "1",
                "format": "json",
                "titles": "|".join(chunk),
            }
        )
        data = _http_get_json(f"{WIKI_API_URL}?{params}")
        q = data.get("query") or {}

        # Map normalized & redirected titles back to original requested titles
        norm_map: Dict[str, str] = {}
        for n in q.get("normalized") or []:
            if isinstance(n, dict) and n.get("from") and n.get("to"):
                norm_map[str(n["from"])] = str(n["to"])
        redir_map: Dict[str, str] = {}
        for r in q.get("redirects") or []:
            if isinstance(r, dict) and r.get("from") and r.get("to"):
                redir_map[str(r["from"])] = str(r["to"])

        page_thumb_by_title: Dict[str, str] = {}
        for page in (q.get("pages") or {}).values():
            if not isinstance(page, dict):
                continue
            ptitle = str(page.get("title") or "").strip()
            thumb = page.get("thumbnail")
            if ptitle and isinstance(thumb, dict):
                src = str(thumb.get("source") or "").strip()
                if src.startswith("http"):
                    page_thumb_by_title[ptitle] = src

        for orig in chunk:
            cur = norm_map.get(orig, orig)
            cur = redir_map.get(cur, cur)
            if cur in page_thumb_by_title:
                result[orig] = page_thumb_by_title[cur]
        time.sleep(0.15)

    return result


def populate_resources_wiki_images(wiki_json_path: Path) -> Tuple[int, int, List[str]]:
    """Populate `image_url` for all entries in `data/resources_wiki.json`."""
    entries = json.loads(wiki_json_path.read_text(encoding="utf-8"))
    if not isinstance(entries, list):
        raise ValueError("resources_wiki.json must be a JSON list")

    title_by_idx: Dict[int, str] = {}
    for idx, item in enumerate(entries):
        if isinstance(item, dict):
            title_by_idx[idx] = _wiki_title_from_entry(item)

    found_map = batch_query_wiki_pageimages(list(title_by_idx.values()), thumb_size=128)

    # Fallback pass for any misses using `name_en`
    missed_indices = [idx for idx, t in title_by_idx.items() if t not in found_map]
    if missed_indices:
        en_titles = [str(entries[idx].get("name_en") or "").strip() for idx in missed_indices]
        fb_map = batch_query_wiki_pageimages(en_titles, thumb_size=128)
        for idx in missed_indices:
            en_t = str(entries[idx].get("name_en") or "").strip()
            if en_t in fb_map:
                found_map[title_by_idx[idx]] = fb_map[en_t]

    updated = 0
    missing: List[str] = []
    for idx, item in enumerate(entries):
        if not isinstance(item, dict):
            continue
        t = title_by_idx.get(idx, "")
        url = found_map.get(t, "")
        if url:
            item["image_url"] = url
            updated += 1
        else:
            item.setdefault("image_url", "")
            missing.append(f"{item.get('id')} ({t})")

    tmp = wiki_json_path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(entries, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(wiki_json_path)
    return updated, len(entries), missing


def sync_wm_thumbs(data_dir: Path) -> Tuple[int, int]:
    """Refresh `thumb` paths in `data/wm_items_dict.json` & `data/prime_prices.json` from WM v2."""
    from src.data_updater import extract_wm_item_thumb
    from src.relic_prices import WM_V2_ITEMS_URL, save_wm_items_dict_from_v2
    from src.wm_rate_limit import build_wm_headers

    req = urllib.request.Request(
        WM_V2_ITEMS_URL,
        headers=build_wm_headers(language="zh-hans", platform="pc"),
    )
    with urllib.request.urlopen(req, timeout=25) as r:
        resp = json.loads(r.read().decode("utf-8"))
    v2_items = resp.get("data", []) if isinstance(resp, dict) else []
    wm_count = save_wm_items_dict_from_v2(v2_items, target_path=data_dir / "wm_items_dict.json")

    thumb_by_slug: Dict[str, str] = {}
    for item in v2_items:
        if not isinstance(item, dict):
            continue
        slug = str(item.get("slug") or "").strip().lower()
        th = extract_wm_item_thumb(item)
        if slug and th:
            thumb_by_slug[slug] = th

    prime_path = data_dir / "prime_prices.json"
    prime_updated = 0
    if prime_path.is_file():
        payload = json.loads(prime_path.read_text(encoding="utf-8"))
        for entry in payload.get("items") or []:
            if not isinstance(entry, dict):
                continue
            slug = str(entry.get("slug") or "").strip().lower()
            th = thumb_by_slug.get(slug, "")
            if th:
                entry["thumb"] = th
                prime_updated += 1
        tmp = prime_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        tmp.replace(prime_path)

    return wm_count, prime_updated


def main() -> int:
    parser = argparse.ArgumentParser(description="拉取固定 UI 图标 (48x48) 并填充材料图鉴 Wiki 图片 URL")
    parser.add_argument(
        "--sync-wm-thumbs",
        action="store_true",
        help="同时从 WM v2 同步 thumb 字段到 data/wm_items_dict.json 与 data/prime_prices.json",
    )
    args = parser.parse_args()

    data_dir = PROJECT_ROOT / "data"
    icons_dir = data_dir / "icons"
    wiki_json = data_dir / "resources_wiki.json"

    print(f"[1/2] Fetching 14 static UI icons -> {icons_dir}")
    ok_icons, failed_icons = fetch_static_icons(icons_dir)
    print(f"Static icons done: {ok_icons}/{len(STATIC_ICON_SPECS)} succeeded.")
    if failed_icons:
        print(f"  Missing static icons: {failed_icons}")

    print(f"\n[2/2] Populating image_url in {wiki_json}")
    ok_wiki, total_wiki, missing_wiki = populate_resources_wiki_images(wiki_json)
    print(f"Resources wiki image_url done: {ok_wiki}/{total_wiki} resolved.")
    if missing_wiki:
        print(f"  Missing wiki image_url ({len(missing_wiki)}): {missing_wiki}")

    if args.sync_wm_thumbs:
        print("\n[Extra] Syncing WM v2 thumb paths into wm_items_dict.json & prime_prices.json ...")
        wm_cnt, prime_cnt = sync_wm_thumbs(data_dir)
        print(f"  wm_items_dict.json: {wm_cnt} items; prime_prices.json: {prime_cnt} thumbs updated.")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
