"""Zero-IP anonymized first-use preload hints encoder & client-side expander.

`radical/vita/radical-first-use.txt` speeds up PS Vita scene loads (no first-frame hitches), but contains
human-readable scene names (col 1) and asset names (col 8, which `runtime/player/first_use.cpp` ignores for
`tex`/`obj` rows). This module strips all game scene and asset strings into a plain numeric index table
(`first-use-hints.json`) using only:
  - BuildSettings scene indices (resolved from the player's own `globalgamemanagers` ClassID 141),
  - Standard Unity serialized file names (`resources.assets`, `sharedassetsN.assets`, etc.),
  - Allowlisted standard Unity shader stage + built-in keyword tokens for `var` rows.

Pure Python (Pyodide-safe).
"""

import re
from pathlib import Path

FORMAT = 1
REQUIRED_KEYS = frozenset(("format", "kinds", "flags", "files", "var_specs", "rows"))
KINDS = ("tex", "obj", "var")
FLAGS = ("-", "L", "LP", "S")
UNITY_FILE_RE = re.compile(
    r"^(Resources/unity default resources|Resources/unity_builtin_extra|"
    r"globalgamemanagers(\.assets)?|resources\.assets|sharedassets\d+\.assets|level\d+)$"
)
# Explicit allowlist of standard Unity built-in shader keywords (rejects any custom/game shader keyword).
ALLOWED_UNITY_KEYWORDS = frozenset((
    "DIRECTIONAL",
    "DIRECTIONAL_COOKIE",
    "DIRLIGHTMAP_COMBINED",
    "DIRLIGHTMAP_OFF",
    "DIRLIGHTMAP_SEPARATE",
    "DYNAMICLIGHTMAP_OFF",
    "DYNAMICLIGHTMAP_ON",
    "ETC1_EXTERNAL_ALPHA",
    "FOG_EXP",
    "FOG_EXP2",
    "FOG_LINEAR",
    "LIGHTMAP_OFF",
    "LIGHTMAP_ON",
    "PIXELSNAP_ON",
    "POINT",
    "POINT_COOKIE",
    "SHADOWS_CUBE",
    "SHADOWS_DEPTH",
    "SHADOWS_OFF",
    "SHADOWS_SCREEN",
    "SHADOWS_SOFT",
    "SOFTPARTICLES_ON",
    "SPOT",
    "UNITY_UI_ALPHACLIP",
    "UNITY_UI_CLIP_RECT",
    "VERTEXLIGHT_ON",
))


def _is_valid_var_spec(spec: str) -> bool:
    if not isinstance(spec, str) or not spec or spec != spec.strip() or "  " in spec:
        return False
    parts = spec.split(" ")
    if parts[0] not in ("vs", "ps"):
        return False
    return all(tok in ALLOWED_UNITY_KEYWORDS for tok in parts[1:])


def build_settings_scenes(steam_data_dir: Path) -> list[str]:
    """Reads Unity 5.3 BuildSettings (ClassID 141) scene stems from the player's `globalgamemanagers`."""
    import layouts
    import sfile
    import values
    from inventory import SOURCE

    ggm = sfile.load(Path(steam_data_dir) / "globalgamemanagers")
    bs = next(o for o in ggm.objects.values() if o.class_id == 141)
    raw_scenes = values.read(layouts.node(141, SOURCE), bs.get_raw_data())["scenes"]
    return [Path(s).stem for s in raw_scenes]


def encode_hints(first_use_path: Path, steam_data_dir: Path) -> dict:
    """Encodes `radical-first-use.txt` into a zero-IP numeric table (refuses any non-Unity filename or custom string)."""
    scenes = build_settings_scenes(steam_data_dir)
    scene_to_idx = {name: i for i, name in enumerate(scenes)}
    kind_to_idx = {k: i for i, k in enumerate(KINDS)}
    flag_to_idx = {f: i for i, f in enumerate(FLAGS)}

    files_set = set()
    vars_set = set()
    parsed = []
    for lineno, line in enumerate(Path(first_use_path).read_text(encoding="utf-8").splitlines(), 1):
        if not line or line.startswith("#"):
            continue
        cols = line.split("\t")
        if len(cols) < 7:
            raise ValueError(f"{first_use_path}:{lineno}: expected >= 7 columns, got {len(cols)}")
        scene, kind, fname, path_id_s, flags, cls_s, size_s = cols[:7]
        col8 = cols[7] if len(cols) > 7 else ""
        if scene not in scene_to_idx:
            raise ValueError(f"{first_use_path}:{lineno}: scene {scene!r} not in BuildSettings")
        if kind not in kind_to_idx:
            raise ValueError(f"{first_use_path}:{lineno}: unknown kind {kind!r}")
        if flags not in flag_to_idx:
            raise ValueError(f"{first_use_path}:{lineno}: unknown flags {flags!r}")
        if not UNITY_FILE_RE.fullmatch(fname):
            raise ValueError(f"{first_use_path}:{lineno}: non-standard Unity file name {fname!r}")
        var_spec = None
        if kind == "var":
            if not _is_valid_var_spec(col8):
                raise ValueError(f"{first_use_path}:{lineno}: non-standard shader variant spec {col8!r}")
            var_spec = col8
            vars_set.add(var_spec)
        files_set.add(fname)
        parsed.append((scene_to_idx[scene], kind_to_idx[kind], fname, int(path_id_s),
                       flag_to_idx[flags], int(cls_s), int(size_s), var_spec))

    files = sorted(files_set)
    file_to_idx = {f: i for i, f in enumerate(files)}
    var_specs = sorted(vars_set)
    var_to_idx = {v: i for i, v in enumerate(var_specs)}

    rows = [
        [s_i, k_i, file_to_idx[fname], pid, fl_i, cls_id, sz, var_to_idx[vs] if vs is not None else -1]
        for s_i, k_i, fname, pid, fl_i, cls_id, sz, vs in parsed
    ]
    return {
        "format": FORMAT,
        "kinds": list(KINDS),
        "flags": list(FLAGS),
        "files": files,
        "var_specs": var_specs,
        "rows": rows,
    }


def validate_hints(doc: dict) -> dict:
    """Validates a plain `first-use-hints.json` document strictly contains zero game-specific strings or extra keys."""
    if not isinstance(doc, dict):
        raise ValueError("first-use-hints.json: expected JSON object")
    extra_keys = set(doc.keys()) - REQUIRED_KEYS
    missing_keys = REQUIRED_KEYS - set(doc.keys())
    if extra_keys or missing_keys:
        raise ValueError(
            f"first-use-hints.json: unexpected schema keys (extra={sorted(extra_keys)}, missing={sorted(missing_keys)})"
        )
    if doc["format"] != FORMAT or isinstance(doc["format"], bool):
        raise ValueError(f"first-use-hints.json: unsupported format {doc['format']!r}")
    if not isinstance(doc["kinds"], list) or tuple(doc["kinds"]) != KINDS:
        raise ValueError("first-use-hints.json: invalid kinds table")
    if not isinstance(doc["flags"], list) or tuple(doc["flags"]) != FLAGS:
        raise ValueError("first-use-hints.json: invalid flags table")
    files = doc["files"]
    var_specs = doc["var_specs"]
    rows = doc["rows"]
    if not isinstance(files, list) or not all(isinstance(f, str) and UNITY_FILE_RE.fullmatch(f) for f in files):
        raise ValueError("first-use-hints.json: invalid or non-standard Unity file name")
    if not isinstance(var_specs, list) or not all(_is_valid_var_spec(v) for v in var_specs):
        raise ValueError("first-use-hints.json: invalid or non-standard shader variant spec")
    if not isinstance(rows, list) or not rows:
        raise ValueError("first-use-hints.json: rows must be a non-empty list")
    for idx, row in enumerate(rows):
        if not isinstance(row, list) or len(row) != 8 or not all(isinstance(x, int) and not isinstance(x, bool) for x in row):
            raise ValueError(f"first-use-hints.json: malformed row #{idx}")
        s_i, k_i, f_i, _pid, fl_i, _cls, _sz, v_i = row
        if s_i < 0 or not (0 <= k_i < len(KINDS)) or not (0 <= f_i < len(files)) or not (0 <= fl_i < len(FLAGS)):
            raise ValueError(f"first-use-hints.json: out-of-range index in row #{idx}")
        if KINDS[k_i] == "var":
            if not (0 <= v_i < len(var_specs)):
                raise ValueError(f"first-use-hints.json: invalid var_spec index in row #{idx}")
        elif v_i != -1:
            raise ValueError(f"first-use-hints.json: non-var row #{idx} must have var_spec_idx == -1")
    return doc


def expand_hints(doc: dict, steam_data_dir: Path) -> bytes:
    """Expands validated `first-use-hints.json` using the player's `globalgamemanagers` into `radical-first-use.txt`."""
    validate_hints(doc)
    scenes = build_settings_scenes(steam_data_dir)
    files = doc["files"]
    var_specs = doc["var_specs"]
    lines = [
        "# radical first-use v1",
        "# scene\tkind\tfile\tpath_id\tflags\tclass\tsize\tname",
    ]
    for s_i, k_i, f_i, pid, fl_i, cls_id, sz, v_i in doc["rows"]:
        if s_i >= len(scenes):
            raise ValueError(f"first-use-hints.json: scene index {s_i} out of range (BuildSettings has {len(scenes)})")
        kind = KINDS[k_i]
        col8 = var_specs[v_i] if kind == "var" else "-"
        lines.append(f"{scenes[s_i]}\t{kind}\t{files[f_i]}\t{pid}\t{FLAGS[fl_i]}\t{cls_id}\t{sz}\t{col8}")
    return ("\n".join(lines) + "\n").encode("utf-8")
