"""Upgrade the installed Mother Russia Bleeds (Unity 5.3.6p5) to a Unity 6000.3.23f1 Windows x64 Mono player.

    python -I tools/upgrade/pipeline.py all|rip|shaders|code|project|build|check|u2 [options]

Stages (docs/upgrade.md):
  rip      AssetRipper exports the game as a 5.3 Unity project (work/rip).
  shaders  The game's compiled shaders as ShaderLab source for Unity 6 (work/shaders).
  code     The game's assemblies, rewritten for Unity 6000.3 and checked against it (work/managed).
  project  The Unity project (work/project): the export, the repair rules, the code as plugins, editor scripts.
  build    The 6000.3 editor imports the project in batch mode and builds the player (work/build/player).
  check    Runs the player on a hidden desktop through a list of scenes and takes screenshots (work/check).
  all      rip, shaders, code, project, build.
  u2       Without any Unity editor: the game's 5.3 data converted to the 6000.3 player's (work/u2/player;
           docs/converter.md). Needs only Unity's player runtime files (MRB_UNITY_RUNTIME).

The game folder is only read. Everything is written under the main checkout's work/.
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import common  # noqa: E402
import paths  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('stage', choices=['all', 'rip', 'shaders', 'code', 'project', 'build', 'check', 'u2'])
    parser.add_argument('--force-rip', action='store_true', help='export again even when the export is current')
    parser.add_argument('--development', action='store_true', help='build a development player')
    parser.add_argument('--scenes', help='check: comma-separated scene names (default: check.DEFAULT_SCENES)')
    parser.add_argument('--real', action='store_true', help='check: run the real 5.3 game (a copy) instead')
    parser.add_argument('--frames', type=int, default=None, help='check: frames to wait per scene before a shot')
    args = parser.parse_args()
    common.below_normal()
    common.log(f'game {paths.game()}; work {paths.work()}')
    stages = ['rip', 'shaders', 'code', 'project', 'build'] if args.stage == 'all' else [args.stage]
    for stage in stages:
        if stage == 'rip':
            import rip

            rip.run(force=args.force_rip)
        elif stage == 'shaders':
            import shaders

            shaders.run()
        elif stage == 'code':
            import code_stage

            code_stage.run()
        elif stage == 'project':
            import project

            project.run()
        elif stage == 'build':
            import build

            build.run(development=args.development)
        elif stage == 'u2':
            import u2

            u2.run()
        elif stage == 'check':
            import check

            check.run(scenes=args.scenes, real=args.real, frames=args.frames)


if __name__ == '__main__':
    main()
