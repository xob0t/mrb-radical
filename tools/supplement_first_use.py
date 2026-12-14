"""Supplement one scene of a generated Vita first-use list from two kinds of PC trace.

Use a no-list, no-prewarm draw trace and, optionally, an object trace made with
normal prewarm and the texture supplement active. See docs/vita-perf.md.
"""

import argparse
import sys
from pathlib import Path


def supplement(base, scene, packed, draws, objects=()):
    lines = base.decode("utf-8").splitlines()
    existing = {}
    end = None
    for i, line in enumerate(lines):
        if not line.startswith(scene + "\t"):
            continue
        end = i + 1
        _, kind, file, path_id, *_ = line.split("\t")
        existing[kind, file, int(path_id)] = i
    if end is None:
        raise ValueError(f"Missing scene in base list: {scene}")

    def during_play(rows, kind):
        return (r for r in rows if r["scene"] == scene and r["phase"] == "run" and r["kind"] == kind)

    # L on a texture can also construct the object. Keep the original allocation
    # order by excluding run-phase constructions at any dependency depth.
    late = {(r["file"], r["path_id"]) for r in during_play(draws, "obj")}
    additions = {}
    for kind, rows, flag in (("tex", draws, "L"), ("obj", objects, "S")):
        for row in during_play(rows, kind):
            key = row["file"], row["path_id"]
            entry = kind, *key
            if kind == "tex":
                if key in late or key not in packed or row["class"] != 28 or row["depth"] != 0:
                    continue
                if entry in existing:
                    i = existing[entry]
                    fields = lines[i].split("\t")
                    if (int(fields[5]), int(fields[6])) != (row["class"], row["size"]):
                        raise ValueError(f"Texture metadata mismatch for {entry}")
                    if fields[4] == "LP":
                        fields[4] = "L"
                        lines[i] = "\t".join(fields)
                    continue
            # S reads even nested object bytes without invoking their loaders.
            if entry not in existing and entry not in additions:
                name = row["name"].replace("\t", " ")[:80]
                additions[entry] = "\t".join(map(str, (scene, *entry, flag, row["class"], row["size"], name)))

    lines[end:end] = additions.values()
    return ("\n".join(lines) + "\n").encode("utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, required=True, help="output of tools/first_use_list.py")
    parser.add_argument("--scene", required=True)
    parser.add_argument("--manifest", type=Path, required=True, help="Vita texture pack manifest.bin")
    parser.add_argument("--draws", type=Path, required=True, help="no-prewarm trace")
    parser.add_argument("--objects", type=Path, help="normal-prewarm trace with texture changes applied")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()

    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
    import locate

    radical = locate.radical_tools("texture-subst", exe=False, needs=("texture_subst",))
    sys.path.insert(0, str(radical / "tools"))
    import first_use
    import subst

    pack = subst.read_manifest(args.manifest.read_bytes())
    packed = {(t.file, t.path_id) for t in pack.textures}
    draws = first_use.read_trace(args.draws)
    objects = first_use.read_trace(args.objects) if args.objects else []
    result = supplement(args.base.read_bytes(), args.scene, packed, draws, objects)
    args.out.write_bytes(result)


if __name__ == "__main__":
    main()
