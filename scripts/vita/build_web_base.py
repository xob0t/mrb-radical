"""Build a browser release on a trusted host with the local game."""

import argparse
import os
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]


def run(script, *args):
    subprocess.run([sys.executable, "-I", script, *args], cwd=REPO, check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--precompile-shaders", action="store_true",
                        help="ship a cache built with psp2cgc instead of compiling on first launch")
    args = parser.parse_args()
    if not os.environ.get("RADICAL_ROOT"):
        sys.exit("Set RADICAL_ROOT to the built Radical checkout")
    schemas = Path(os.environ["RADICAL_ROOT"]).resolve() / "work" / "typetrees"
    # The converter normally shares the main checkout's work directory.
    work = REPO / "work"
    os.environ["MRB_WORK"] = str(work)
    os.environ["MRB_PLAYER"] = str(work / "u2" / "player")
    os.environ["MRB_RADICAL_WORK"] = str(work / "radical")
    if not os.environ.get("MRB_UNITY_RUNTIME"):
        os.environ["MRB_UNITY_RUNTIME"] = str(work / "unity-runtime")
        run("tools/upgrade/convert/runtime.py", os.environ["MRB_UNITY_RUNTIME"])
    run("tools/upgrade/pipeline.py", "u2")
    run("tools/textures/build_pack.py")
    shaders = (["--precompile-shaders", "--precompile-backend", "psp2cgc"] if args.precompile_shaders
               else ["--first-launch-shaders"])
    run("radical/build.py", "--arch", "armv7", "--dn2cpp-trim-reflection",
        *shaders, "--schemas", schemas)
    with tempfile.TemporaryDirectory(dir=REPO / "work", prefix="web-release-") as tmp:
        staged = Path(tmp) / "data"
        run("scripts/vita/stage_data.py", "--local", staged, "--schemas", schemas)
        run("scripts/vita/stage_web.py", "--staged", staged, "--schemas", schemas, "--bundle")


if __name__ == "__main__":
    main()
