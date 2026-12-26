"""Build and stage MRB's 100% open-source, zero-encryption browser VPK builder locally."""

import argparse
import os
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]


def run(cmd, cwd=REPO):
    subprocess.run(cmd, cwd=cwd, check=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--aot-toolchain", required=True, help="folder holding Radical's aot-toolchain-v1 artifacts")
    ap.add_argument("--mrb-aot-wasm", required=True, help="published tools/web-aot/MrbAotWasm output directory")
    ap.add_argument("--unity-runtime", help="Unity 6000.3.23f1 runtime dir (default: work/unity-runtime)")
    ap.add_argument("--out", default=str(REPO / "work" / "web-site"), help="output static site directory")
    ap.add_argument("--serve", nargs="?", const=8080, type=int, metavar="PORT")
    a = ap.parse_args()

    rad_env = os.environ.get("RADICAL_ROOT")
    if not rad_env:
        sys.exit("Set RADICAL_ROOT to the Radical checkout")
    radical = Path(rad_env).resolve()
    schemas = radical / "work" / "typetrees"
    unity_rt = Path(a.unity_runtime).resolve() if a.unity_runtime else (REPO / "work" / "unity-runtime")
    if not (unity_rt / "Managed" / "UnityEngine.CoreModule.dll").is_file():
        run([sys.executable, "-I", "tools/upgrade/convert/runtime.py", str(unity_rt)])

    out = Path(a.out).resolve()
    run([sys.executable, "-I", "scripts/vita/stage_web.py", "--assemble-site", str(out), "--radical", str(radical)])
    cmd = [
        sys.executable, "-I", "scripts/vita/stage_web.py",
        "--stage-open-base", str(out / "web" / "base"),
        "--radical", str(radical),
        "--aot-toolchain", str(Path(a.aot_toolchain).resolve()),
        "--mrb-aot-wasm", str(Path(a.mrb_aot_wasm).resolve()),
        "--unity-runtime", str(unity_rt),
        "--schemas", str(schemas),
    ]
    if a.serve is not None:
        cmd += ["--serve", str(a.serve)]
    run(cmd)


if __name__ == "__main__":
    main()
