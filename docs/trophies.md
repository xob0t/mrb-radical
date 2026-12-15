# PS Vita Trophies

Mother Russia Bleeds on Radical ships native PS Vita trophy support (`MRBR00001_00`, Sony `large` policy: 1 Platinum + 33 trophies, 1,005 points) built on Radical's native `SceNpTrophy` runtime (`Radical.Trophy::Unlock(int)`) and clean-room TRP v2 packager (`tools/web-builder/trp.py`).

## Requirements on PS Vita

- **PS Vita on retail firmware (HENkaku / Ensō):** install the [NoTrpDrm](https://github.com/Rinnegatamante/NoTrpDrm) taiHEN plugin under `*main` in `ur0:tai/config.txt` and reboot.
  - NoTrpDrm patches the firmware's NP communication-signature and `TROPHY.TRP` signature checks so unsigned homebrew trophy sets register and unlock cleanly.
  - **NoNpDrm is not a substitute** — it does not patch trophy signature verification.
  - Without NoTrpDrm, trophy setup fails gracefully (`0x8055160b`, `0x8055160c`, or `0x80551617`), Radical logs a single warning and disables trophies for the session, and gameplay continues unaffected.
- **Vita3K:** accepts unsigned trophy packs directly with no plugin required.
- **Local-only / PSN caution:** homebrew trophy sets (`MRBR00001_00`) are not registered on Sony's servers. Treat them as local-only and do not sync a console containing homebrew trophy databases with a live PlayStation Network account.

## Trophy set (`MRBR00001_00`)

All 33 Steam achievements for Steam app `361300` match `GameAchievements.AchievementType` (`TRUE_WARRIOR`..`DONT_PLAY_WITH_KNIVES`) 1:1 and are paired with the Platinum trophy (`id = 0`, *Mother Russia Bleeds Platinum*, awarded automatically by `SceNpTrophy` once trophies `1..33` are unlocked):

- **`trophies.lock`** (repo root) locks the integer ID order (`1..33`). **Never renumber or reuse shipped IDs:** `SceNpTrophy` indexes unlocks by integer trophy ID (`0..127`), not by key name.
- **Grade fitting (`tools/mrb_trophies.py:fit_grades`):** deterministically assigns Gold (`90` pts), Silver (`30` pts), and Bronze (`15` pts) from Steam's public global unlock percentages into Sony's `large` point budget (950–1,050 points; 5 Gold + 9 Silver + 19 Bronze = 1,005 points).
- **Content hygiene:** achievement titles, descriptions, hidden flags, global unlock percentages, and icons are fetched from public keyless Steam endpoints into `work/trophies/cache/` (gitignored) on the user's machine at build time and are never committed to git.

### Icons

Resolved PNGs are written under `work/trophies/resolved/` at build time (never committed):

- **`ICON0.PNG` (320×176 RGBA):** center-cropped and Lanczos-resampled from MRB's Steam store capsule/header art (`work/trophies/cache/store_banner.jpg`), or overridden with `--icon0 PATH`.
- **`TROP000.PNG` (240×240 RGBA, Platinum):** drawn deterministically with Pillow.
- **`TROP001.PNG`..`TROP033.PNG` (240×240 RGBA):** Lanczos-resampled from cached Steam achievement icons (`work/trophies/cache/icons/`).
- **Offline fallback:** `build --offline` and `meta --offline` work without network access; if no local cache exists, they fall back cleanly to `trophies.lock` keys and deterministic Pillow placeholder icons.

## Runtime wiring

1. **Managed bridge (`radical/compat/MrbTrophies.cs`, compiled into `MrbRadical.dll`):**
   - Declares Radical's internal calls `Radical.Trophy.Unlock(int)` and `Radical.Trophy.Available()`.
   - Maps all 33 `GameAchievements.AchievementType` enum values 1:1 to locked trophy IDs `1..33` (enforced by `tools/test_mrb_trophies.py`).
   - `MrbTrophies.Unlock(GameAchievements.AchievementType)` forwards live achievement unlocks to `Radical.Trophy.Unlock(id)` inside a `try/catch`.
   - `MrbTrophies.Sync(Dictionary<GameAchievements.AchievementType, bool>)` iterates already-unlocked entries from `Savegame.nekro` and calls `Unlock` on boot (Radical's native worker deduplicates against the system trophy database without re-toasting).
   - Passing `-mrb-trophies off` on the game command line disables managed trophy calls (in addition to Radical's native `RADICAL_TROPHIES=0` environment variable).
2. **IL pass (`radical/passes/Platform.cs` on `MRB.Game`):**
   - Hooks entry to `Toolbox.SetAchievement(GameAchievements.AchievementType, bool)` → `MrbRadical.MrbTrophies.Unlock(achievement)` before `Toolbox.platformManager` / Steam checks so unlocks run unconditionally on Vita and PC.
   - Hooks entry to `Toolbox.CheckAchievements(Dictionary<GameAchievements.AchievementType, bool>)` (called unconditionally by `Toolbox.LoadData(SaveData)`) → `MrbRadical.MrbTrophies.Sync(achievements)` before any `PlatformManager` guard.

## CLI usage

```powershell
# 1. Fetch public Steam metadata, global unlock percentages, icons, and store banner
python -I tools/mrb_trophies.py fetch

# 2. Build work/trophies/TROPHY.TRP and work/trophies/trophies.tsv
RADICAL_ROOT=<radical> python -I tools/mrb_trophies.py build

# 3. Verify container, SFM/PNG integrity, and Sony psp2pubcmd (when installed)
RADICAL_ROOT=<radical> python -I tools/mrb_trophies.py verify

# Inspect or extract a TRP archive
RADICAL_ROOT=<radical> python -I tools/mrb_trophies.py dump work/trophies/TROPHY.TRP --extract work/trophies/dump

# Export trophies.json + same-origin trophy_icons.zip (for web-builder / inspection)
python -I tools/mrb_trophies.py meta --out work/trophies/trophies.json --icons-zip work/trophies/trophy_icons.zip
# Or via the build wrapper:
python -I radical/build.py --export-trophies
```

### Automatic VPK integration (`radical/build.py`)

When building a PS Vita VPK (`--arch armv7` with default stages or an explicit `vpk` stage), `radical/build.py` automatically runs `tools/mrb_trophies.py build` and passes `--vita-trophy MRBR00001_00=<trp>` to Radical's `tools/recovered/build.py`, injecting `sce_sys/trophy/MRBR00001_00/TROPHY.TRP` into the VPK:

```powershell
# Default Vita VPK build (includes trophies automatically)
RADICAL_ROOT=<radical> MRB_PLAYER=<u2 player> python -I radical/build.py \
    --arch armv7 --dn2cpp-trim-reflection --precompile-shaders

# Opt out of automatic trophy packaging
RADICAL_ROOT=<radical> MRB_PLAYER=<u2 player> python -I radical/build.py \
    --arch armv7 --no-trophies

# Supply a custom TROPHY.TRP directly
RADICAL_ROOT=<radical> MRB_PLAYER=<u2 player> python -I radical/build.py \
    --arch armv7 --vita-trophy MRBR00001_00=path/to/TROPHY.TRP
```

PC x64 builds (`--arch x64`) and Vita pre-VPK stages (`recover repair link il2cpp`, `package`) do not build or require `TROPHY.TRP`.

## Testing checklist

### Local checks (PC, no console required)

```powershell
# Unit tests (trophies.lock <-> MrbTrophies.cs parity, grade fitter, TRP build/verify, build.py wrapper)
RADICAL_ROOT=<radical> python -I -m unittest tools/test_mrb_trophies.py -v

# PC smoke run with Radical's trophy stub enabled
$env:RADICAL_TROPHIES_TEST='1'; $env:RADICAL_WINDOW='hidden'; $env:RADICAL_AUDIO='null'
<radical>/build/radical.exe --game <u2 player> \
    --game-assembly work/radical/recovered-build/x64-dn2cpp/GameAssembly.dll \
    --schemas <radical>/work/typetrees --frames 120
```

### PS Vita & Vita3K checklist

1. **Setup dialog:** boot the VPK and confirm Radical logs `trophy: setup dialog started for MRBR00001_00` → `trophy: ready: 34 trophies in set`, and **Mother Russia Bleeds** appears in the Vita Trophies app with 34 entries (`ICON0.PNG` + `TROP000.PNG`..`TROP033.PNG`).
2. **Live unlock toast:** trigger an achievement in gameplay (e.g. `STRIKE` or `PUNCHER`) and verify the native Vita trophy toast pops and `trophy: unlocked trophy <id>` is logged.
3. **Save sync on boot:** boot with a `Savegame.nekro` containing unlocked achievements and verify they sync cleanly without re-toasting already-unlocked trophies.
4. **Without NoTrpDrm (retail Vita):** confirm setup fails gracefully and gameplay continues normally.
5. **Opt-out switches:** confirm both `RADICAL_TROPHIES=0` (native) and `-mrb-trophies off` (managed) suppress unlocks cleanly.
