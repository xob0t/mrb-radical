"""Clean-room MIT PS Vita trophy packager for Mother Russia Bleeds (MRBR00001_00, Steam app 361300).

Fetches public Steam achievement metadata and icons at build time into work/trophies/cache/ (never committed
to git), deterministically fits trophy grades to Sony's `large` point budget (950-1,050 points), composes
ICON0.PNG (320x176 RGBA) and TROP000.PNG..TROP033.PNG (240x240 RGBA), and builds/verifies TROPHY.TRP via
Radical's MIT `tools/web-builder/trp.py`.

Usage:
    python -I tools/mrb_trophies.py fetch [--out DIR] [--force]
    python -I tools/mrb_trophies.py build [--out DIR] [--lock PATH] [--icon0 PATH] [--offline] [--force]
    python -I tools/mrb_trophies.py meta --out PATH [--icons-zip PATH] [--lock PATH] [--cache-dir DIR] [--offline]
    python -I tools/mrb_trophies.py verify [TROPHY.TRP] [--no-pubcmd]
    python -I tools/mrb_trophies.py dump TROPHY.TRP [--extract DIR]
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import io
import json
import math
import os
import re
import secrets
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
if str(REPO / "scripts") not in sys.path:
    sys.path.insert(0, str(REPO / "scripts"))

NP_COMM_ID = "MRBR00001_00"
STEAM_APP_ID = 361300
POLICY = "large"
VERSION = "01.00"
TITLE = "Mother Russia Bleeds"
DETAIL = "Trophies for Mother Russia Bleeds."
PLATINUM_NAME = "Mother Russia Bleeds Platinum"
PLATINUM_DETAIL = "Unlock every trophy in Mother Russia Bleeds."

DEFAULT_LOCK = REPO / "trophies.lock"
DEFAULT_OUT = REPO / "work" / "trophies"

TROPHY_POINTS = {"P": 0, "G": 90, "S": 30, "B": 15}
POLICY_BUDGETS = {
    "large": (950, 1050),
    "small": (285, 315),
}
ICON0_SIZE = (320, 176)
TROPHY_ICON_SIZE = (240, 240)
NAME_MAX_BYTES = 127
DETAIL_MAX_BYTES = 1023

STEAM_ACHIEVEMENTS_URL = f"https://steamcommunity.com/stats/{STEAM_APP_ID}/achievements?l=english"
STEAM_PERCENTAGES_URL = (
    f"https://api.steampowered.com/ISteamUserStats/GetGlobalAchievementPercentagesForApp/v2/?gameid={STEAM_APP_ID}"
)
STEAM_ICON_BASE = f"https://cdn.fastly.steamstatic.com/steamcommunity/public/images/apps/{STEAM_APP_ID}"
STEAM_STORE_FALLBACK_BANNERS = (
    f"https://shared.fastly.steamstatic.com/store_item_assets/steam/apps/{STEAM_APP_ID}/capsule_616x353.jpg",
    f"https://shared.fastly.steamstatic.com/store_item_assets/steam/apps/{STEAM_APP_ID}/header.jpg",
)
USER_AGENT = "mrb-radical-trophies/1.0 (https://github.com/xob0t/mrb-radical)"

_SSR_RE = re.compile(r'<script[^>]+id="valve-ssr-data"[^>]*>(.*?)</script>', re.S)
_TRP_MOD = None


def _load_trp():
    """Lazily loads Radical's MIT `tools/web-builder/trp.py` (directly in Pyodide, else via `scripts/locate.py`)."""
    global _TRP_MOD
    if _TRP_MOD is not None:
        return _TRP_MOD
    try:
        import trp as mod  # noqa: E402
        _TRP_MOD = mod
        return mod
    except ImportError:
        pass
    import locate  # noqa: E402

    radical_root = locate.radical(needs=("web_builder",), exe=False)
    trp_path = radical_root / "tools" / "web-builder" / "trp.py"
    if not trp_path.is_file():
        raise FileNotFoundError(f"Radical trp.py not found at {trp_path}")
    spec = importlib.util.spec_from_file_location("_radical_trp", trp_path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["_radical_trp"] = mod
    spec.loader.exec_module(mod)
    _TRP_MOD = mod
    return mod


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.parent / f".{path.name}.tmp-{secrets.token_hex(6)}"
    try:
        tmp.write_bytes(data)
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


def _atomic_write_text(path: Path, text: str) -> None:
    _atomic_write_bytes(path, text.encode("utf-8"))


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def read_lock(path: Path = DEFAULT_LOCK) -> list[tuple[int, str]]:
    """Reads `trophies.lock` (`<id>\\t<steam_api_name>`) and validates contiguous 1..N IDs."""
    lock_path = Path(path)
    if not lock_path.is_file():
        raise ValueError(f"trophy lock file not found: {lock_path}")
    entries: list[tuple[int, str]] = []
    seen_ids: set[int] = set()
    seen_keys: set[str] = set()
    for lineno, raw in enumerate(lock_path.read_text(encoding="utf-8").splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split("\t") if "\t" in line else line.split()
        if len(parts) != 2:
            raise ValueError(f"{lock_path}:{lineno}: expected '<id>\\t<key>', got {raw!r}")
        try:
            tid = int(parts[0])
        except ValueError:
            raise ValueError(f"{lock_path}:{lineno}: invalid integer id {parts[0]!r}") from None
        key = parts[1].strip()
        if not key:
            raise ValueError(f"{lock_path}:{lineno}: empty achievement key")
        if tid in seen_ids:
            raise ValueError(f"{lock_path}:{lineno}: duplicate trophy id {tid}")
        if key in seen_keys:
            raise ValueError(f"{lock_path}:{lineno}: duplicate achievement key {key!r}")
        seen_ids.add(tid)
        seen_keys.add(key)
        entries.append((tid, key))
    if not entries:
        raise ValueError(f"{lock_path}: no trophy entries found")
    entries.sort(key=lambda item: item[0])
    expected = list(range(1, len(entries) + 1))
    got = [tid for tid, _ in entries]
    if got != expected:
        raise ValueError(f"{lock_path}: trophy IDs must be contiguous 1..{len(entries)}, got {got}")
    return entries


def fit_grades(
    keys: list[str] | tuple[str, ...],
    pct_by_key: dict[str, float] | None,
    policy: str = POLICY,
) -> dict[str, str]:
    """Deterministically assigns Sony trophy grades ('G', 'S', 'B') from Steam global unlock percentages.

    Rarest achievements (lowest global unlock percentage) receive the highest grades. Ties are broken
    deterministically by input key order. The resulting total points are guaranteed to fall within Sony's
    policy budget (`large`: 950..1050, `small`: 285..315; G=90, S=30, B=15).
    """
    if policy not in POLICY_BUDGETS:
        raise ValueError(f"unsupported trophy policy {policy!r}; expected one of {sorted(POLICY_BUDGETS)}")
    n = len(keys)
    if n == 0:
        raise ValueError("fit_grades requires at least one trophy key")
    if len(set(keys)) != n:
        raise ValueError("fit_grades received duplicate trophy keys")

    lo, hi = POLICY_BUDGETS[policy]
    mid = (lo + hi) / 2.0
    if n * TROPHY_POINTS["B"] > hi or n * TROPHY_POINTS["G"] < lo:
        raise ValueError(
            f"cannot fit {n} trophies into {policy!r} budget [{lo}, {hi}] "
            f"(possible range [{n * TROPHY_POINTS['B']}, {n * TROPHY_POINTS['G']}])"
        )

    # Ideal grade mix targets (~15% Gold, ~30% Silver, ~55% Bronze for large sets;
    # ~10% Gold, ~25% Silver, ~65% Bronze for small sets).
    target_g_ratio = 0.15 if policy == "large" else 0.10
    target_s_ratio = 0.30 if policy == "large" else 0.25

    best_score = None
    best_counts = None
    for g in range(n + 1):
        for s in range(n - g + 1):
            b = n - g - s
            pts = g * TROPHY_POINTS["G"] + s * TROPHY_POINTS["S"] + b * TROPHY_POINTS["B"]
            if not (lo <= pts <= hi):
                continue
            # Prefer sets with at least one Gold and one Silver when feasible.
            missing_tiers = (1 if g == 0 else 0) + (1 if s == 0 else 0) + (1 if b == 0 else 0)
            ratio_err = 4.0 * ((g / n) - target_g_ratio) ** 2 + ((s / n) - target_s_ratio) ** 2
            budget_err = abs(pts - mid) / 1000.0
            score = (missing_tiers, round(ratio_err + budget_err * 0.05, 12), abs(pts - mid), -pts, g, s)
            if best_score is None or score < best_score:
                best_score = score
                best_counts = (g, s, b)

    if best_counts is None:
        raise ValueError(f"no valid (G, S, B) triple fits {n} trophies into {policy!r} budget [{lo}, {hi}]")

    g_count, s_count, _b_count = best_counts
    pcts = pct_by_key or {}

    def _sort_key(pair: tuple[int, str]) -> tuple[float, int]:
        idx, key = pair
        raw = pcts.get(key)
        try:
            val = float(raw) if raw is not None else 50.0
            if not math.isfinite(val):
                val = 50.0
        except (TypeError, ValueError):
            val = 50.0
        return (val, idx)

    ordered = [key for _, key in sorted(enumerate(keys), key=_sort_key)]
    grades: dict[str, str] = {}
    for rank, key in enumerate(ordered):
        if rank < g_count:
            grades[key] = "G"
        elif rank < g_count + s_count:
            grades[key] = "S"
        else:
            grades[key] = "B"
    return grades


def _http_get(url: str, timeout: float = 30.0) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def parse_steam_ssr_html(html: str, app_id: int = STEAM_APP_ID) -> dict:
    """Extracts achievement metadata, fallback percentages, and store banner URLs from Steam SSR HTML."""
    match = _SSR_RE.search(html)
    if not match:
        raise ValueError("Steam achievements page did not contain <script id='valve-ssr-data'> JSON")
    ssr = json.loads(match.group(1))
    render_ctx = ssr.get("renderContext") or {}
    raw_qd = render_ctx.get("queryData")
    if not raw_qd:
        raise ValueError("valve-ssr-data missing renderContext.queryData")
    qd = json.loads(raw_qd) if isinstance(raw_qd, str) else raw_qd

    achievements: dict[str, dict] = {}
    internal_to_api: dict[str, str] = {}
    ssr_pcts_by_internal: dict[str, float] = {}
    banner_urls: list[str] = []

    store_base = ((ssr.get("Config") or {}).get("STORE_ITEM_BASE_URL") or "").rstrip("/")

    for q in qd.get("queries") or []:
        qk = q.get("queryKey")
        data = (q.get("state") or {}).get("data")
        if not isinstance(qk, list) or not isinstance(data, dict):
            continue
        if len(qk) >= 3 and qk[0] == "achievements" and qk[2] == "schema_v2":
            for group in data.get("groups") or []:
                for item in group.get("achievements") or []:
                    api_name = item.get("api_name")
                    if not api_name:
                        continue
                    ikey = item.get("internal_key")
                    if ikey is not None:
                        internal_to_api[str(ikey)] = api_name
                    achievements[api_name] = {
                        "api_name": api_name,
                        "name": str(item.get("name") or api_name),
                        "description": str(item.get("description") or ""),
                        "hidden": bool(item.get("hidden", False)),
                        "icon_achieved": str(item.get("icon_achieved") or ""),
                        "icon_unachieved": str(item.get("icon_unachieved") or ""),
                    }
        elif len(qk) >= 3 and qk[0] == "achievements" and qk[2] == "globalpercentages":
            raw_pcts = data.get("percentages") or {}
            if isinstance(raw_pcts, dict):
                for k, v in raw_pcts.items():
                    try:
                        ssr_pcts_by_internal[str(k)] = float(v)
                    except (TypeError, ValueError):
                        pass
        elif len(qk) >= 3 and qk[0] == "StoreItem" and "include_assets" in str(qk[2]):
            fmt = str(data.get("asset_url_format") or "")
            if store_base and fmt:
                for field in ("main_capsule", "header", "header_2x"):
                    fname = data.get(field)
                    if fname:
                        banner_urls.append(f"{store_base}/{fmt.replace('${FILENAME}', str(fname))}")

    fallback_pcts: dict[str, float] = {}
    for ikey, val in ssr_pcts_by_internal.items():
        api_name = internal_to_api.get(ikey)
        if api_name:
            fallback_pcts[api_name] = val

    for url in STEAM_STORE_FALLBACK_BANNERS:
        if url not in banner_urls:
            banner_urls.append(url)

    return {
        "app_id": app_id,
        "achievements": achievements,
        "fallback_percentages": fallback_pcts,
        "banner_urls": banner_urls,
    }


def parse_steam_percentages_json(raw: bytes) -> dict[str, float]:
    """Parses Steam's GetGlobalAchievementPercentagesForApp/v2 JSON response."""
    doc = json.loads(raw.decode("utf-8"))
    items = (doc.get("achievementpercentages") or {}).get("achievements") or []
    out: dict[str, float] = {}
    for item in items:
        name = item.get("name")
        if name is None:
            continue
        try:
            out[str(name)] = float(item.get("percent"))
        except (TypeError, ValueError):
            pass
    return out


def fetch_steam_cache(
    out_dir: Path = DEFAULT_OUT,
    *,
    force: bool = False,
    http_get=None,
    cache_dir: Path | None = None,
    required_keys: list[str] | None = None,
) -> dict:
    """Fetches public Steam metadata, global unlock percentages, achievement icons, and store banner.

    Runs incrementally when cached metadata already exists so previously interrupted icon/banner downloads
    complete cleanly on retry. Validates that `required_keys` (if provided) are present before persisting metadata.
    """
    if http_get is None:
        http_get = _http_get
    resolved_cache = Path(cache_dir) if cache_dir is not None else (Path(out_dir) / "cache")
    icons_dir = resolved_cache / "icons"
    resolved_cache.mkdir(parents=True, exist_ok=True)
    icons_dir.mkdir(parents=True, exist_ok=True)
    meta_path = resolved_cache / "steam_achievements.json"

    cached = None
    if meta_path.is_file() and not force:
        loaded = json.loads(meta_path.read_text(encoding="utf-8"))
        loaded_achs = loaded.get("achievements") or {}
        if loaded_achs and (not required_keys or all(k in loaded_achs for k in required_keys)):
            cached = loaded

    if cached is None:
        html = http_get(STEAM_ACHIEVEMENTS_URL).decode("utf-8", errors="replace")
        parsed = parse_steam_ssr_html(html, STEAM_APP_ID)
        parsed_achs = parsed["achievements"]
        if not parsed_achs:
            raise ValueError(f"Steam returned zero achievements for app {STEAM_APP_ID}")
        if required_keys:
            missing = [k for k in required_keys if k not in parsed_achs]
            if missing:
                raise ValueError(
                    f"Steam achievement schema for app {STEAM_APP_ID} is missing {len(missing)} locked key(s): "
                    + ", ".join(missing[:5])
                )
        pcts: dict[str, float] = {}
        try:
            pcts = parse_steam_percentages_json(http_get(STEAM_PERCENTAGES_URL))
        except Exception as exc:
            print(f"[mrb_trophies] warning: Steam percentages WebAPI failed ({exc}); using SSR percentages")
            pcts = dict(parsed["fallback_percentages"])
        for k, v in parsed["fallback_percentages"].items():
            pcts.setdefault(k, v)
        cached = {
            "app_id": STEAM_APP_ID,
            "achievements": parsed_achs,
            "percentages": pcts,
            "banner_urls": parsed["banner_urls"],
        }
        _atomic_write_text(meta_path, json.dumps(cached, indent=2, sort_keys=True, ensure_ascii=False) + "\n")

    achievements = cached.get("achievements") or {}
    downloaded_icons = 0
    for api_name, info in sorted(achievements.items()):
        icon_file = str(info.get("icon_achieved") or "").strip()
        if not icon_file:
            continue
        ext = Path(icon_file).suffix.lower() or ".jpg"
        dst = icons_dir / f"{api_name}{ext}"
        if dst.is_file() and dst.stat().st_size > 0 and not force:
            continue
        url = icon_file if icon_file.startswith("http") else f"{STEAM_ICON_BASE}/{icon_file}"
        icon_bytes = http_get(url)
        if not icon_bytes:
            raise ValueError(f"Steam returned empty icon response for {api_name} ({url})")
        _atomic_write_bytes(dst, icon_bytes)
        downloaded_icons += 1

    banner_path = resolved_cache / "store_banner.jpg"
    banner_fetched = False
    if force or not banner_path.is_file():
        urls = list(cached.get("banner_urls") or []) + list(STEAM_STORE_FALLBACK_BANNERS)
        last_err = None
        for url in urls:
            try:
                raw_banner = http_get(url)
                if raw_banner:
                    _atomic_write_bytes(banner_path, raw_banner)
                    banner_fetched = True
                    break
            except Exception as exc:
                last_err = exc
        if not banner_path.is_file() and last_err is not None:
            print(f"[mrb_trophies] warning: could not fetch store banner ({last_err}); ICON0 fallback will be used")

    print(
        f"[mrb_trophies] cache ready at {resolved_cache}: {len(achievements)} achievements, "
        f"{downloaded_icons} icons downloaded, banner={'fetched' if banner_fetched else ('cached' if banner_path.is_file() else 'missing')}"
    )
    return cached


def _lanczos():
    from PIL import Image

    return getattr(getattr(Image, "Resampling", Image), "LANCZOS")


def _encode_png(img) -> bytes:
    buf = io.BytesIO()
    img.convert("RGBA").save(buf, format="PNG", compress_level=9)
    return buf.getvalue()


def _cover_fit(img, target_size: tuple[int, int]):
    """Resizes and center-crops `img` to fill `target_size` exactly without distortion."""
    tw, th = target_size
    sw, sh = img.size
    if sw <= 0 or sh <= 0:
        raise ValueError(f"invalid source image size {img.size}")
    scale = max(tw / sw, th / sh)
    nw = max(tw, int(round(sw * scale)))
    nh = max(th, int(round(sh * scale)))
    resized = img.convert("RGBA").resize((nw, nh), _lanczos())
    left = (nw - tw) // 2
    top = (nh - th) // 2
    return resized.crop((left, top, left + tw, top + th))


def _draw_centered_text(draw, xy: tuple[int, int], text: str, *, font, fill) -> None:
    cx, cy = xy
    if hasattr(draw, "textbbox"):
        left, top, right, bottom = draw.textbbox((0, 0), text, font=font)
        tw, th = right - left, bottom - top
        draw.text((cx - tw // 2 - left, cy - th // 2 - top), text, font=font, fill=fill)
    else:
        tw, th = draw.textsize(text, font=font)
        draw.text((cx - tw // 2, cy - th // 2), text, font=font, fill=fill)


def render_icon0(banner_bytes: bytes | None = None) -> bytes:
    """Composes ICON0.PNG (320x176 RGBA) from Steam store banner art or deterministic offline fallback."""
    from PIL import Image, ImageDraw, ImageFont

    if banner_bytes:
        with Image.open(io.BytesIO(banner_bytes)) as src:
            return _encode_png(_cover_fit(src, ICON0_SIZE))

    w, h = ICON0_SIZE
    img = Image.new("RGBA", (w, h), (22, 16, 20, 255))
    draw = ImageDraw.Draw(img)

    # Vertical crimson-to-charcoal background bands.
    for y in range(h):
        t = y / max(1, h - 1)
        r = int(round(92 * (1.0 - t) + 20 * t))
        g = int(round(18 * (1.0 - t) + 14 * t))
        b = int(round(22 * (1.0 - t) + 18 * t))
        draw.line([(0, y), (w - 1, y)], fill=(r, g, b, 255))

    # Diagonal industrial stripe and crisp outer frame.
    draw.polygon([(0, h - 42), (w, h - 68), (w, h - 44), (0, h - 18)], fill=(158, 28, 34, 255))
    draw.rectangle([(6, 6), (w - 7, h - 7)], outline=(216, 186, 128, 255), width=2)
    draw.rectangle([(12, 12), (w - 13, h - 13)], outline=(120, 34, 38, 255), width=1)

    font = ImageFont.load_default()
    _draw_centered_text(draw, (w // 2, h // 2 - 14), "MOTHER RUSSIA BLEEDS", font=font, fill=(246, 238, 224, 255))
    _draw_centered_text(draw, (w // 2, h // 2 + 12), "PS VITA TROPHIES", font=font, fill=(224, 194, 134, 255))
    return _encode_png(img)


def render_platinum_icon() -> bytes:
    """Draws deterministic TROP000.PNG (240x240 RGBA) for Mother Russia Bleeds Platinum."""
    from PIL import Image, ImageDraw, ImageFont

    w, h = TROPHY_ICON_SIZE
    cx, cy = w // 2, h // 2
    img = Image.new("RGBA", (w, h), (18, 18, 24, 255))
    draw = ImageDraw.Draw(img)

    # Subtle layered slate/crimson background.
    for y in range(h):
        t = y / max(1, h - 1)
        r = int(round(46 * (1.0 - t) + 16 * t))
        g = int(round(22 * (1.0 - t) + 18 * t))
        b = int(round(32 * (1.0 - t) + 28 * t))
        draw.line([(0, y), (w - 1, y)], fill=(r, g, b, 255))

    # Outer double border + corner rivets.
    draw.rectangle([(6, 6), (w - 7, h - 7)], outline=(202, 214, 232, 255), width=3)
    draw.rectangle([(14, 14), (w - 15, h - 15)], outline=(156, 40, 46, 255), width=2)
    for rx, ry in ((22, 22), (w - 23, 22), (22, h - 23), (w - 23, h - 23)):
        draw.ellipse([(rx - 4, ry - 4), (rx + 4, ry + 4)], fill=(214, 224, 240, 255))

    # Octagonal platinum shield.
    radius = 70
    oct_pts = [
        (
            cx + int(round(radius * math.cos(math.radians(22.5 + 45 * k)))),
            cy - 8 + int(round(radius * math.sin(math.radians(22.5 + 45 * k)))),
        )
        for k in range(8)
    ]
    draw.polygon(oct_pts, fill=(44, 52, 68, 255), outline=(224, 236, 252, 255))
    inner_r = 56
    inner_pts = [
        (
            cx + int(round(inner_r * math.cos(math.radians(22.5 + 45 * k)))),
            cy - 8 + int(round(inner_r * math.sin(math.radians(22.5 + 45 * k)))),
        )
        for k in range(8)
    ]
    draw.polygon(inner_pts, fill=(138, 24, 30, 255), outline=(194, 210, 234, 255))

    # 5-point platinum star at center.
    star_pts = []
    for i in range(10):
        ang = math.radians(-90 + i * 36)
        r_cur = 38 if i % 2 == 0 else 16
        star_pts.append((cx + int(round(r_cur * math.cos(ang))), cy - 10 + int(round(r_cur * math.sin(ang)))))
    draw.polygon(star_pts, fill=(232, 242, 255, 255), outline=(112, 130, 158, 255))

    # Bottom banner + label.
    draw.rectangle([(36, h - 54), (w - 37, h - 26)], fill=(24, 28, 38, 255), outline=(208, 220, 238, 255), width=2)
    font = ImageFont.load_default()
    _draw_centered_text(draw, (cx, h - 40), "MRB PLATINUM", font=font, fill=(238, 245, 255, 255))
    return _encode_png(img)


def render_trophy_icon(raw_bytes: bytes | None = None, *, tid: int = 1, grade: str = "B") -> bytes:
    """Builds a 240x240 RGBA trophy icon from Steam art (Lanczos) or deterministic placeholder."""
    from PIL import Image, ImageDraw, ImageFont

    if raw_bytes:
        with Image.open(io.BytesIO(raw_bytes)) as src:
            return _encode_png(src.convert("RGBA").resize(TROPHY_ICON_SIZE, _lanczos()))

    palette = {
        "G": ((198, 156, 52, 255), (242, 212, 114, 255), "GOLD"),
        "S": ((142, 154, 172, 255), (216, 224, 236, 255), "SILVER"),
        "B": ((156, 98, 56, 255), (218, 158, 108, 255), "BRONZE"),
    }
    rim, hi, label = palette.get(grade, palette["B"])
    w, h = TROPHY_ICON_SIZE
    cx, cy = w // 2, h // 2
    img = Image.new("RGBA", (w, h), (26, 22, 26, 255))
    draw = ImageDraw.Draw(img)

    draw.rectangle([(8, 8), (w - 9, h - 9)], outline=rim, width=4)
    draw.rectangle([(18, 18), (w - 19, h - 19)], outline=(96, 26, 30, 255), width=2)
    draw.ellipse([(cx - 56, cy - 66), (cx + 56, cy + 46)], fill=(42, 34, 38, 255), outline=hi, width=4)
    draw.ellipse([(cx - 42, cy - 52), (cx + 42, cy + 32)], fill=rim, outline=(28, 22, 24, 255), width=2)

    font = ImageFont.load_default()
    _draw_centered_text(draw, (cx, cy - 10), f"#{tid:03d}", font=font, fill=(20, 18, 20, 255))
    _draw_centered_text(draw, (cx, h - 42), label, font=font, fill=hi)
    return _encode_png(img)


def _sanitize_text(text: str, *, max_bytes: int, single_line: bool, fallback: str) -> str:
    cleaned = "".join(ch for ch in (text or "") if ord(ch) >= 0x20 or (not single_line and ch == "\n"))
    if single_line:
        cleaned = " ".join(cleaned.split())
    else:
        cleaned = cleaned.strip()
    if not cleaned:
        cleaned = fallback
    encoded = cleaned.encode("utf-8")
    if len(encoded) <= max_bytes:
        return cleaned
    # Truncate cleanly at a UTF-8 character boundary.
    chars = []
    total = 0
    for ch in cleaned:
        clen = len(ch.encode("utf-8"))
        if total + clen > max_bytes:
            break
        chars.append(ch)
        total += clen
    return "".join(chars).rstrip() or fallback


def _humanize_key(key: str) -> str:
    return key.replace("_", " ").title()


def _find_cached_icon(icons_dir: Path, api_name: str) -> Path | None:
    for ext in (".jpg", ".jpeg", ".png", ".webp"):
        cand = icons_dir / f"{api_name}{ext}"
        if cand.is_file():
            return cand
    return None


def _load_cache_data(cache_dir: Path) -> dict | None:
    meta_path = cache_dir / "steam_achievements.json"
    if not meta_path.is_file():
        return None
    return json.loads(meta_path.read_text(encoding="utf-8"))


def _resolve_trophy_set(
    lock_path: Path,
    cache_dir: Path,
    *,
    icon0_override: Path | None = None,
    offline: bool = False,
    force: bool = False,
) -> tuple[list[dict], bytes, dict[int, bytes], dict]:
    """Resolves trophy metadata, grades, ICON0.PNG, and TROP000..TROP033 PNG bytes."""
    locked = read_lock(lock_path)
    keys = [key for _, key in locked]

    if not offline:
        cache_data = fetch_steam_cache(cache_dir=cache_dir, force=force, required_keys=keys)
    else:
        cache_data = _load_cache_data(cache_dir)

    using_placeholders = cache_data is None
    if using_placeholders:
        print(
            f"[mrb_trophies] offline mode with no cache at {cache_dir}: "
            "falling back to trophies.lock keys and generated placeholder icons"
        )
        steam_achs: dict[str, dict] = {}
        pct_by_key: dict[str, float] = {}
    else:
        steam_achs = cache_data.get("achievements") or {}
        pct_by_key = cache_data.get("percentages") or {}
        if not offline:
            missing_keys = [k for k in keys if k not in steam_achs]
            if missing_keys:
                raise ValueError(
                    f"Steam cache at {cache_dir} is missing {len(missing_keys)} locked key(s): "
                    + ", ".join(missing_keys[:5])
                )

    grades = fit_grades(keys, pct_by_key, policy=POLICY)

    trophies: list[dict] = [
        {
            "id": 0,
            "key": "PLATINUM",
            "ttype": "P",
            "hidden": False,
            "name": PLATINUM_NAME,
            "detail": PLATINUM_DETAIL,
            "percent": None,
        }
    ]
    for tid, key in locked:
        info = steam_achs.get(key) or {}
        fallback_name = _humanize_key(key)
        name = _sanitize_text(
            str(info.get("name") or fallback_name),
            max_bytes=NAME_MAX_BYTES,
            single_line=True,
            fallback=fallback_name,
        )
        detail = _sanitize_text(
            str(info.get("description") or f"Unlock {fallback_name}."),
            max_bytes=DETAIL_MAX_BYTES,
            single_line=False,
            fallback="",
        )
        pct_val = pct_by_key.get(key)
        trophies.append(
            {
                "id": tid,
                "key": key,
                "ttype": grades[key],
                "hidden": bool(info.get("hidden", False)),
                "name": name,
                "detail": detail,
                "percent": round(float(pct_val), 2) if pct_val is not None else None,
            }
        )

    banner_bytes = None
    if icon0_override is not None:
        banner_bytes = Path(icon0_override).read_bytes()
    else:
        for cand in (cache_dir / "store_banner.jpg", cache_dir / "store_banner.png"):
            if cand.is_file():
                banner_bytes = cand.read_bytes()
                break
    icon0_png = render_icon0(banner_bytes)

    icons_dir = cache_dir / "icons"
    trophy_pngs: dict[int, bytes] = {0: render_platinum_icon()}
    for item in trophies[1:]:
        tid = item["id"]
        icon_file = _find_cached_icon(icons_dir, item["key"])
        raw_icon = icon_file.read_bytes() if (icon_file is not None and icon_file.stat().st_size > 0) else None
        if not raw_icon and not offline:
            raise ValueError(
                f"missing or empty cached icon for {item['key']} in {icons_dir}; re-run online fetch or pass --offline"
            )
        trophy_pngs[tid] = render_trophy_icon(raw_icon, tid=tid, grade=item["ttype"])

    grade_counts = {g: sum(1 for t in trophies if t["ttype"] == g) for g in ("P", "G", "S", "B")}
    total_points = sum(TROPHY_POINTS[t["ttype"]] for t in trophies)
    summary = {
        "total_points": total_points,
        "grades": grade_counts,
        "placeholder_mode": using_placeholders,
    }
    return trophies, icon0_png, trophy_pngs, summary


def build_trophies(
    *,
    out_dir: Path = DEFAULT_OUT,
    lock_path: Path = DEFAULT_LOCK,
    icon0_path: Path | None = None,
    offline: bool = False,
    force: bool = False,
) -> Path:
    """Builds `TROPHY.TRP`, `trophies.tsv`, and resolved PNGs into `out_dir`."""
    trp = _load_trp()
    out_dir = Path(out_dir)
    cache_dir = out_dir / "cache"
    trophies, icon0_png, trophy_pngs, summary = _resolve_trophy_set(
        lock_path,
        cache_dir,
        icon0_override=icon0_path,
        offline=offline,
        force=force,
    )

    trp_trophies = [
        {
            "id": t["id"],
            "ttype": t["ttype"],
            "hidden": t["hidden"],
            "name": t["name"],
            "detail": t["detail"],
        }
        for t in trophies
    ]
    trp_bytes = trp.build_trp_pack(
        NP_COMM_ID,
        TITLE,
        DETAIL,
        trp_trophies,
        icon0_png,
        trophy_pngs,
        policy=POLICY,
        trophies_version=VERSION,
    )
    trp.verify_trp_comm_id(trp_bytes, NP_COMM_ID)

    trp_path = out_dir / "TROPHY.TRP"
    _atomic_write_bytes(trp_path, trp_bytes)

    resolved_dir = out_dir / "resolved"
    resolved_dir.mkdir(parents=True, exist_ok=True)
    _atomic_write_bytes(resolved_dir / "ICON0.PNG", icon0_png)
    for tid, raw in sorted(trophy_pngs.items()):
        _atomic_write_bytes(resolved_dir / f"TROP{tid:03d}.PNG", raw)

    tsv_lines = [f"np_comm_id\t{NP_COMM_ID}"]
    for t in trophies[1:]:
        pct_str = "" if t["percent"] is None else f"{t['percent']:.2f}"
        hidden_str = "yes" if t["hidden"] else "no"
        tsv_lines.append(f"{t['id']}\t{t['key']}\t{t['ttype']}\t{hidden_str}\t{pct_str}\t{t['name']}")
    _atomic_write_text(out_dir / "trophies.tsv", "\n".join(tsv_lines) + "\n")

    gc = summary["grades"]
    print(
        f"[mrb_trophies] built {trp_path} ({len(trp_bytes):,} bytes, sha256={_sha256_bytes(trp_bytes)[:12]}): "
        f"{NP_COMM_ID}, {len(trophies)} trophies "
        f"({gc['P']}P/{gc['G']}G/{gc['S']}S/{gc['B']}B = {summary['total_points']} pts)"
    )
    return trp_path


def export_meta(
    *,
    out_path: Path,
    icons_zip: Path | None = None,
    lock_path: Path = DEFAULT_LOCK,
    cache_dir: Path | None = None,
    offline: bool = False,
) -> Path:
    """Exports `trophies.json` and optional deterministic `trophy_icons.zip`."""
    resolved_cache = Path(cache_dir) if cache_dir is not None else (DEFAULT_OUT / "cache")
    trophies, icon0_png, trophy_pngs, summary = _resolve_trophy_set(
        lock_path,
        resolved_cache,
        offline=offline,
    )
    manifest = {
        "np_comm_id": NP_COMM_ID,
        "steam_app_id": STEAM_APP_ID,
        "policy": POLICY,
        "version": VERSION,
        "title": TITLE,
        "detail": DETAIL,
        "icon0": "ICON0.PNG",
        "total_points": summary["total_points"],
        "grades": summary["grades"],
        "trophies": [
            {
                "id": t["id"],
                "key": t["key"],
                "ttype": t["ttype"],
                "hidden": t["hidden"],
                "name": t["name"],
                "detail": t["detail"],
                "percent": t["percent"],
                "icon": f"TROP{t['id']:03d}.PNG",
            }
            for t in trophies
        ],
    }
    out_file = Path(out_path)
    _atomic_write_text(out_file, json.dumps(manifest, indent=2, ensure_ascii=False) + "\n")

    if icons_zip is not None:
        zip_path = Path(icons_zip)
        zip_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = zip_path.parent / f".{zip_path.name}.tmp-{secrets.token_hex(6)}"
        try:
            with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_STORED) as zf:
                entries = [("ICON0.PNG", icon0_png)] + [
                    (f"TROP{tid:03d}.PNG", raw) for tid, raw in sorted(trophy_pngs.items())
                ]
                for name, raw in entries:
                    zi = zipfile.ZipInfo(filename=name, date_time=(2026, 1, 1, 0, 0, 0))
                    zi.compress_type = zipfile.ZIP_STORED
                    zf.writestr(zi, raw)
            os.replace(tmp, zip_path)
        finally:
            if tmp.exists():
                try:
                    tmp.unlink()
                except OSError:
                    pass
        print(f"[mrb_trophies] wrote {out_file} and {zip_path}")
    else:
        print(f"[mrb_trophies] wrote {out_file}")
    return out_file


def build_trp_from_web_base(base_dir: Path, *, log=print) -> bytes:
    """Pyodide-safe browser builder entry point: packs `TROPHY.TRP` from staged `base/trophies.json` +
    `base/trophy_icons.zip` (falling back to generated icons only if an entry is absent)."""
    trp = _load_trp()
    base = Path(base_dir)
    meta_path = base / "trophies.json"
    if not meta_path.is_file():
        raise FileNotFoundError(f"missing {meta_path}")
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    if meta.get("np_comm_id") != NP_COMM_ID:
        raise ValueError(f"trophies.json np_comm_id {meta.get('np_comm_id')!r} != {NP_COMM_ID!r}")
    trophies = meta.get("trophies")
    if not isinstance(trophies, list) or not trophies:
        raise ValueError("trophies.json contains no trophies")

    icons: dict[str, bytes] = {}
    icons_zip = base / "trophy_icons.zip"
    if icons_zip.is_file():
        with zipfile.ZipFile(icons_zip, "r") as zf:
            for info in zf.infolist():
                if info.is_dir():
                    continue
                icons[Path(info.filename).name] = zf.read(info)

    icon0_name = meta.get("icon0") or "ICON0.PNG"
    icon0_png = icons.get(icon0_name)
    if icon0_png is None:
        banner = None
        store_dir = base / "store"
        for cand in ("capsule.jpg", "hero.jpg"):
            p = store_dir / cand
            if p.is_file():
                banner = p.read_bytes()
                break
        icon0_png = render_icon0(banner)

    trp_trophies = []
    trophy_pngs: dict[int, bytes] = {}
    for t in trophies:
        tid = int(t["id"])
        ttype = str(t["ttype"])
        trp_trophies.append({
            "id": tid,
            "ttype": ttype,
            "hidden": bool(t.get("hidden", False)),
            "name": str(t["name"]),
            "detail": str(t["detail"]),
        })
        icon_name = t.get("icon") or f"TROP{tid:03d}.PNG"
        png = icons.get(icon_name)
        if png is None:
            png = render_platinum_icon() if tid == 0 else render_trophy_icon(None, tid=tid, grade=ttype)
        trophy_pngs[tid] = png

    trp_bytes = trp.build_trp_pack(
        NP_COMM_ID,
        str(meta.get("title") or TITLE),
        str(meta.get("detail") or DETAIL),
        trp_trophies,
        icon0_png,
        trophy_pngs,
        policy=str(meta.get("policy") or POLICY),
        trophies_version=str(meta.get("version") or VERSION),
    )
    trp.verify_trp_comm_id(trp_bytes, NP_COMM_ID)
    if log:
        log(f"[mrb_trophies] packed TROPHY.TRP ({len(trp_bytes):,} bytes, {len(trp_trophies)} trophies)")
    return trp_bytes


def find_psp2pubcmd() -> Path | None:
    """Locates Sony's `psp2pubcmd.exe` if installed locally (PATH or standard Program Files path)."""
    found = shutil.which("psp2pubcmd") or shutil.which("psp2pubcmd.exe")
    if found:
        return Path(found)
    for env_key in ("ProgramFiles(x86)", "ProgramFiles"):
        base = os.environ.get(env_key)
        if not base:
            continue
        cand = Path(base) / "SCE" / "PSP2" / "Tools" / "Publishing Tools" / "bin" / "psp2pubcmd.exe"
        if cand.is_file():
            return cand
    return None


def _check_pubcmd_output(stdout: str, stderr: str) -> tuple[list[str], bool]:
    """Returns `(unexpected_issues, saw_unsigned_notice)` from `psp2pubcmd file_verify --iformat psp2_trp`.

    For unsigned homebrew trophy packs, Sony's `psp2pubcmd` emits `[Info]`/`[Debug]` status lines
    and `[Error]\\t<file>:TROPCONF.SFM: Not signed.`. Any other `[Error]`/`[Fatal]`/`[Warn]` (or unknown)
    diagnostic line fails verification.
    """
    issues: list[str] = []
    saw_unsigned = False
    combined = (stdout or "").splitlines() + (stderr or "").splitlines()
    for raw in combined:
        line = raw.strip()
        if not line:
            continue
        if line.startswith("[Info]") or line.startswith("[Debug]"):
            continue
        if line.startswith("[Error]"):
            msg = line[len("[Error]") :].strip()
            if msg == "TROPCONF.SFM: Not signed." or msg.endswith(":TROPCONF.SFM: Not signed."):
                saw_unsigned = True
                continue
            issues.append(line)
            continue
        if line == "TROPCONF.SFM: Not signed." or line.endswith(":TROPCONF.SFM: Not signed."):
            saw_unsigned = True
            continue
        issues.append(line)
    return issues, saw_unsigned


def verify_trp(
    trp_path: Path,
    *,
    run_pubcmd: bool = True,
    expected_comm_id: str = NP_COMM_ID,
    expected_trophy_count: int = 34,
) -> dict:
    """Verifies a TROPHY.TRP container, SFM metadata, PNG dimensions, and optionally `psp2pubcmd`."""
    trp = _load_trp()
    path = Path(trp_path)
    if not path.is_file():
        raise FileNotFoundError(f"TROPHY.TRP not found: {path}")
    raw = path.read_bytes()
    entries = trp.verify_trp_comm_id(raw, expected_comm_id)

    for required in ("TROPCONF.SFM", "TROP.SFM", "ICON0.PNG"):
        if required not in entries:
            raise ValueError(f"{path}: missing required entry {required}")

    for sfm_name in ("TROPCONF.SFM", "TROP.SFM"):
        sfm_bytes = entries[sfm_name]
        if not sfm_bytes.startswith(b"<!--Sce-Np-Trophy-Signature:"):
            raise ValueError(f"{path}: {sfm_name} must begin with Sce-Np-Trophy-Signature comment")
        if b"<?xml" in sfm_bytes[:128]:
            raise ValueError(f"{path}: {sfm_name} must not contain an <?xml?> declaration")

    conf_root = ET.fromstring(entries["TROPCONF.SFM"])
    trop_root = ET.fromstring(entries["TROP.SFM"])
    for sfm_name, root in (("TROPCONF.SFM", conf_root), ("TROP.SFM", trop_root)):
        if root.tag != "trophyconf":
            raise ValueError(f"{path}: {sfm_name} root tag is {root.tag!r}, expected 'trophyconf'")
        if root.attrib.get("version") != "1.1":
            raise ValueError(f"{path}: {sfm_name} version is {root.attrib.get('version')!r}, expected '1.1'")
        if root.attrib.get("platform") != "psp2":
            raise ValueError(f"{path}: {sfm_name} platform is {root.attrib.get('platform')!r}, expected 'psp2'")
        if root.attrib.get("policy") != POLICY:
            raise ValueError(f"{path}: {sfm_name} policy is {root.attrib.get('policy')!r}, expected {POLICY!r}")
        cid = (root.findtext("npcommid") or "").strip()
        if cid != expected_comm_id:
            raise ValueError(f"{path}: {sfm_name} <npcommid> is {cid!r}, expected {expected_comm_id!r}")
        ver = (root.findtext("trophyset-version") or "").strip()
        if ver != VERSION:
            raise ValueError(f"{path}: {sfm_name} <trophyset-version> is {ver!r}, expected {VERSION!r}")

    conf_pl = conf_root.find("parental-level")
    trop_pl = trop_root.find("parental-level")
    if conf_pl is None or trop_pl is None or (conf_pl.text or "").strip() != (trop_pl.text or "").strip():
        raise ValueError(f"{path}: <parental-level> missing or differs between TROPCONF.SFM and TROP.SFM")

    policy = conf_root.attrib.get("policy", "")
    conf_trophies = conf_root.findall("trophy")
    trop_trophies = trop_root.findall("trophy")
    if len(conf_trophies) != len(trop_trophies) or not conf_trophies:
        raise ValueError(
            f"{path}: trophy count mismatch (TROPCONF={len(conf_trophies)}, TROP={len(trop_trophies)})"
        )
    if expected_trophy_count is not None and len(conf_trophies) != expected_trophy_count:
        raise ValueError(
            f"{path}: expected {expected_trophy_count} trophies, found {len(conf_trophies)}"
        )

    trp._validate_png_bytes(entries["ICON0.PNG"], ICON0_SIZE, "ICON0.PNG")

    total_points = 0
    for idx, (ct, tt) in enumerate(zip(conf_trophies, trop_trophies)):
        expected_id = f"{idx:03d}"
        if ct.attrib.get("id") != expected_id or tt.attrib.get("id") != expected_id:
            raise ValueError(f"{path}: trophy #{idx} id mismatch ({ct.attrib.get('id')!r} vs {tt.attrib.get('id')!r})")
        for attr in ("ttype", "hidden", "pid"):
            if ct.attrib.get(attr) != tt.attrib.get(attr):
                raise ValueError(
                    f"{path}: trophy {expected_id} attribute {attr!r} differs between TROPCONF.SFM and TROP.SFM"
                )
        ttype = ct.attrib.get("ttype", "")
        pid = ct.attrib.get("pid", "")
        if idx == 0:
            if ttype != "P" or pid != "-1":
                raise ValueError(f"{path}: trophy 000 must be Platinum (ttype='P', pid='-1'), got ({ttype!r}, {pid!r})")
        else:
            if ttype not in ("G", "S", "B"):
                raise ValueError(f"{path}: trophy {expected_id} has invalid ttype {ttype!r}")
            if pid != "000":
                raise ValueError(f"{path}: trophy {expected_id} must link to Platinum pid='000', got {pid!r}")
        total_points += TROPHY_POINTS[ttype]
        png_name = f"TROP{idx:03d}.PNG"
        if png_name not in entries:
            raise ValueError(f"{path}: missing required icon {png_name}")
        trp._validate_png_bytes(entries[png_name], TROPHY_ICON_SIZE, png_name)

    lo, hi = POLICY_BUDGETS[policy]
    if not (lo <= total_points <= hi):
        raise ValueError(f"{path}: point total {total_points} outside {policy!r} budget [{lo}, {hi}]")

    pubcmd_result = None
    if run_pubcmd:
        pubcmd = find_psp2pubcmd()
        if pubcmd is not None:
            proc = subprocess.run(
                [str(pubcmd), "file_verify", "--iformat", "psp2_trp", str(path)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
            )
            issues, saw_unsigned = _check_pubcmd_output(proc.stdout, proc.stderr)
            pubcmd_result = {
                "exe": str(pubcmd),
                "returncode": proc.returncode,
                "stdout": proc.stdout,
                "stderr": proc.stderr,
                "issues": issues,
            }
            if issues:
                raise ValueError(
                    f"psp2pubcmd reported unexpected issues for {path}:\n" + "\n".join(f"  {l}" for l in issues)
                )
            if proc.returncode not in (0, 1):
                raise ValueError(
                    f"psp2pubcmd exited abnormally (code {proc.returncode}) for {path}: "
                    f"{(proc.stdout or proc.stderr or 'no output').strip()}"
                )
            if proc.returncode == 1 and not saw_unsigned:
                raise ValueError(
                    f"psp2pubcmd failed (exit 1 without unsigned TROPCONF.SFM notice) for {path}: "
                    f"{(proc.stdout or proc.stderr or 'no output').strip()}"
                )
            print(f"[mrb_trophies] psp2pubcmd OK (only expected unsigned notice): {pubcmd.name}")
        else:
            print("[mrb_trophies] psp2pubcmd not installed; skipped Sony Publishing Tools check")

    print(
        f"[mrb_trophies] verify OK: {path} ({expected_comm_id}, {len(conf_trophies)} trophies, "
        f"{total_points} pts, {len(entries)} entries, sha256={_sha256_bytes(raw)[:12]})"
    )
    return {
        "comm_id": expected_comm_id,
        "trophy_count": len(conf_trophies),
        "total_points": total_points,
        "entries": list(entries.keys()),
        "pubcmd": pubcmd_result,
    }


def dump_trp(trp_path: Path, *, extract_dir: Path | None = None) -> dict[str, bytes]:
    """Inspects and optionally extracts a TROPHY.TRP container."""
    trp = _load_trp()
    path = Path(trp_path)
    raw = path.read_bytes()
    entries = trp.unpack_trp(raw)

    print(f"TROPHY.TRP: {path} ({len(raw):,} bytes, {len(entries)} entries, sha256={_sha256_bytes(raw)[:12]})")
    for name, data in entries.items():
        print(f"  {name:16s} {len(data):8d} bytes  sha256={_sha256_bytes(data)[:12]}")

    if "TROPCONF.SFM" in entries:
        root = ET.fromstring(entries["TROPCONF.SFM"])
        comm = (root.findtext("npcommid") or "").strip()
        policy = root.attrib.get("policy", "")
        trophies = root.findall("trophy")
        pts = sum(TROPHY_POINTS.get(t.attrib.get("ttype", ""), 0) for t in trophies)
        print(f"  metadata: npcommid={comm} policy={policy} trophies={len(trophies)} points={pts}")

    if extract_dir is not None:
        out = Path(extract_dir)
        out.mkdir(parents=True, exist_ok=True)
        out_resolved = out.resolve()
        for name, data in entries.items():
            dst = (out_resolved / name).resolve()
            if dst.parent != out_resolved:
                raise ValueError(f"refusing unsafe TRP entry path {name!r}")
            _atomic_write_bytes(dst, data)
        print(f"  extracted {len(entries)} files to {out}")

    return entries


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="Mother Russia Bleeds PS Vita trophy packager (MRBR00001_00).")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_fetch = sub.add_parser("fetch", help="Fetch Steam achievement metadata, icons, and store banner into cache.")
    p_fetch.add_argument("--out", type=Path, default=DEFAULT_OUT, help="Trophies work directory (default: work/trophies)")
    p_fetch.add_argument("--force", action="store_true", help="Re-download cached metadata and icons")

    p_build = sub.add_parser("build", help="Build TROPHY.TRP and trophies.tsv.")
    p_build.add_argument("--out", type=Path, default=DEFAULT_OUT, help="Output directory (default: work/trophies)")
    p_build.add_argument("--lock", type=Path, default=DEFAULT_LOCK, help="Path to trophies.lock")
    p_build.add_argument("--icon0", type=Path, default=None, help="Override image for ICON0.PNG (resized to 320x176)")
    p_build.add_argument("--offline", action="store_true", help="Never contact Steam; use cache or placeholders")
    p_build.add_argument("--force", action="store_true", help="Refresh Steam cache before building")

    p_meta = sub.add_parser("meta", help="Export trophies.json and optional same-origin trophy_icons.zip.")
    p_meta.add_argument("--out", type=Path, required=True, help="Output path for trophies.json")
    p_meta.add_argument("--icons-zip", type=Path, default=None, help="Optional output path for trophy_icons.zip")
    p_meta.add_argument("--lock", type=Path, default=DEFAULT_LOCK, help="Path to trophies.lock")
    p_meta.add_argument("--cache-dir", type=Path, default=None, help="Steam cache directory (default: work/trophies/cache)")
    p_meta.add_argument("--offline", action="store_true", help="Never contact Steam; use cache or placeholders")

    p_verify = sub.add_parser("verify", help="Verify TROPHY.TRP structure, SFM/PNG integrity, and psp2pubcmd.")
    p_verify.add_argument("trp", nargs="?", type=Path, default=DEFAULT_OUT / "TROPHY.TRP", help="Path to TROPHY.TRP")
    p_verify.add_argument("--no-pubcmd", action="store_true", help="Skip Sony psp2pubcmd.exe verification")

    p_dump = sub.add_parser("dump", help="Inspect or extract entries from a TROPHY.TRP archive.")
    p_dump.add_argument("trp", type=Path, help="Path to TROPHY.TRP")
    p_dump.add_argument("--extract", type=Path, default=None, help="Extract all entries into this directory")
    return ap


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(errors="replace")
            except Exception:
                pass

    args = build_parser().parse_args(argv)
    try:
        if args.cmd == "fetch":
            fetch_steam_cache(args.out, force=args.force)
        elif args.cmd == "build":
            build_trophies(
                out_dir=args.out,
                lock_path=args.lock,
                icon0_path=args.icon0,
                offline=args.offline,
                force=args.force,
            )
        elif args.cmd == "meta":
            export_meta(
                out_path=args.out,
                icons_zip=args.icons_zip,
                lock_path=args.lock,
                cache_dir=args.cache_dir,
                offline=args.offline,
            )
        elif args.cmd == "verify":
            verify_trp(args.trp, run_pubcmd=not args.no_pubcmd)
        elif args.cmd == "dump":
            dump_trp(args.trp, extract_dir=args.extract)
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
