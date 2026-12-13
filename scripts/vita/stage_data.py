"""Stages MRB's Unity 6 data and type-tree schema to the Vita host (Vita3K) or a PS Vita console (--console HOST).

Adapted from xob0t/rubinite-radical and xob0t/t2d-radical (MIT, (c) 2026 xob0t) scripts/vita/stage_data.py.

    RADICAL_ROOT=<radical> MRB_PLAYER=<player> python -I scripts/vita/stage_data.py
        [--game <player>] [--schemas <radical>/work/typetrees] [--texture-pack work/textures/pack | --full]
        [--console <host> [--probe]] [--local <dir>] [--dry-run] [--force] [--keep N]

- Stages `Mother Russia Bleeds_Data` without `Managed` and `Plugins` to `ux0:radical-data/mrb/Data` (from
  `radical/pack.json`'s `vita.data`) and the `6000.3.23f1` schema to `ux0:radical-data/mrb/typetrees`.
- Slim by default: includes `radical-textures/` and `radical-textures.required` from `tools/textures/build_pack.py`
  and leaves out every `.resS` stream file that only substituted textures read.
- On the Vita host: uploads to a temp folder, verifies every file's size and SHA-256, and publishes atomically under
  `flock` on `stage-mrb.lock` (writing `ux0:radical-data/mrb/stage.request`, updating symlinks, pruning old versions
  not held by running Vita3K sessions).
- On a real console (`--console HOST`): stages each part inside the console's own lock (`device.wrapper_env(host)`),
  verifies free space and every file's SHA-256 via Radical's console agent, and publishes via `device.publish`.
"""

import argparse
import ftplib
import functools
import hashlib
import importlib.util
import io
import json
import os
import posixpath
import re
import secrets
import shlex
import shutil
import stat
import subprocess
import sys
import tarfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "tools" / "upgrade"))
import locate  # noqa: E402
import paths  # noqa: E402

RADICAL = locate.radical_tools("recovered", "texture-subst", exe=False, needs=("pipeline", "vita_target", "texture_subst"))
import pack as packs  # noqa: E402
import subst  # noqa: E402
import vita  # noqa: E402

_spec = importlib.util.spec_from_file_location("mrb_port_build", REPO / "radical" / "build.py")
port_build = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(port_build)

TEXTURE_PACK = REPO / "work" / "textures" / "pack"
TEXTURES_DIR = subst.DEFAULT_FOLDER
FIRST_USE_NAME = "radical-first-use.txt"
DEFAULT_FIRST_USE = REPO / "radical" / "vita" / FIRST_USE_NAME
_local_config = None


def local_config():
    global _local_config
    if _local_config is None:
        spec = importlib.util.spec_from_file_location("radical_local_config", RADICAL / "tools" / "local_config.py")
        _local_config = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(_local_config)
    return _local_config


def vita_host():
    lc = local_config()
    try:
        return lc.vita_ssh()
    except lc.Missing as e:
        sys.exit(f"stage_data.py: {e}")


def ux0():
    lc = local_config()
    try:
        return f"{lc.vita_root()}/data/Vita3K/ux0"
    except lc.Missing as e:
        sys.exit(f"stage_data.py: {e}")


def dest():
    return f"{ux0()}/radical-data"


def port_dest():
    return f"{dest()}/mrb"


def request():
    return f"{port_dest()}/stage.request"


def __getattr__(name):
    lazy = {"HOST": vita_host, "UX0": ux0, "DEST": dest, "PORT_DEST": port_dest, "REQUEST": request}
    if name in lazy:
        return lazy[name]()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


RECORD = ".radical-stage"
MANIFEST = ".radical-stage.json"
SCHEMAS = ("6000.3.23f1",)
LEFT_OUT = ("Managed", "Plugins")
KEEP = 2
LOCK_NAME = "stage-mrb"

VERIFY_FN = r"""
import hashlib, json, os, sys
def verify(d):
    try:
        m = json.load(open(os.path.join(d, ".radical-stage.json")))
    except (OSError, ValueError):
        return "no readable manifest"
    files = m.get("files") if isinstance(m, dict) else None
    if (not isinstance(files, list) or not isinstance(m.get("digest"), str) or not m["digest"] or
            not all(isinstance(f, dict) and isinstance(f.get("name"), str) and type(f.get("size")) is int and
                    isinstance(f.get("sha256"), str) for f in files)):
        return "a malformed manifest"
    want = {f["name"]: f for f in files}
    have = set()
    for root, dirs, files in os.walk(d):
        for n in files:
            rel = os.path.relpath(os.path.join(root, n), d).replace(os.sep, "/")
            if rel not in (".radical-stage.json", ".radical-stage"):
                have.add(rel)
    bad = sorted(have ^ set(want))
    for name, f in want.items():
        p = os.path.join(d, name)
        if name in have and (os.path.islink(p) or os.path.getsize(p) != f["size"]):
            bad.append(name)
        elif name in have:
            h = hashlib.sha256()
            with open(p, "rb") as fh:
                for chunk in iter(lambda: fh.read(1 << 20), b""):
                    h.update(chunk)
            if h.hexdigest() != f["sha256"]:
                bad.append(name)
    if bad:
        return "staged copy differs from its manifest: " + ", ".join(bad[:10])
    with open(os.path.join(d, ".radical-stage"), "w") as fh:
        fh.write(m["digest"] + "\n")
    return None
"""

VERIFY = VERIFY_FN + r"""
why = verify(sys.argv[1])
if why:
    print(why)
    sys.exit(1)
"""

PUBLISH = VERIFY_FN + r"""
import fcntl, re, secrets, shutil, signal
signal.signal(signal.SIGHUP, signal.SIG_IGN)
signal.signal(signal.SIGPIPE, signal.SIG_IGN)
a = json.loads(sys.argv[1])
out = []

def say(line):
    out.append(line)

def record(d):
    try:
        return open(os.path.join(d, ".radical-stage")).read().strip()
    except OSError:
        return ""

def remove_free(path):
    fd = os.open(path + ".hold", os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            say("kept " + os.path.basename(path) + ": a run holds it")
            return
        shutil.rmtree(path)
        os.unlink(path + ".hold")
        say("removed " + os.path.basename(path))
    finally:
        os.close(fd)

def requested():
    names = {}
    try:
        for line in open(a["request"]):
            k, _, v = line.strip().partition(" ")
            if k in ("data", "schemas") and v.startswith(a["ux0"] + "/"):
                names[k] = os.path.basename(v)
    except OSError:
        pass
    return names

def finish(code):
    try:
        print("\n".join(out), flush=True)
    except OSError:
        pass
    sys.exit(code)

current = requested()
chosen = {}
for e in a["entries"]:
    dest, digest, tmp, key = e["dest"], e["digest"], e["tmp"], e["key"]
    parent, base = os.path.dirname(dest), os.path.basename(dest)
    os.makedirs(parent, exist_ok=True)
    pat = re.compile(re.escape(base) + r"\.v-" + digest[:16] + r"(\.r[0-9a-f]{12})?$")
    cands = sorted(n for n in os.listdir(parent) if pat.match(n) and os.path.isdir(os.path.join(parent, n))
                   and not os.path.islink(os.path.join(parent, n)))
    if current.get(key) in cands:
        cands.remove(current[key])
        cands.insert(0, current[key])
    if tmp:
        for c in cands:
            why = verify(os.path.join(parent, c))
            if why is None:
                chosen[key] = c
                break
            say(c + " on the Vita host does not match its manifest (" + why + ")")
            try:
                os.unlink(os.path.join(parent, c, ".radical-stage"))
            except OSError:
                pass
        if key in chosen:
            shutil.rmtree(tmp)
            say("verified the existing " + chosen[key])
        else:
            name = base + ".v-" + digest[:16]
            if os.path.lexists(os.path.join(parent, name)):
                name += ".r" + secrets.token_hex(6)
            os.rename(tmp, os.path.join(parent, name))
            chosen[key] = name
            say("installed " + name)
    else:
        for c in cands:
            if record(os.path.join(parent, c)) == digest:
                chosen[key] = c
                break
        if key not in chosen:
            say("no verified " + base + ".v-" + digest[:16] + " on the Vita host; send it again (--force)")
            finish(3)

req = a["request"]
os.makedirs(os.path.dirname(req), exist_ok=True)
tmp_req = req + ".tmp-" + str(os.getpid())
with open(tmp_req, "w") as fh:
    fh.write("# scripts/vita/stage_data.py (mrb-radical): the staged versions, read once by a run\n")
    for e in a["entries"]:
        fh.write(e["key"] + " " + a["ux0"] + "/" + os.path.relpath(os.path.join(os.path.dirname(e["dest"]),
                                                                             chosen[e["key"]]), a["root"]) + "\n")
    fh.flush()
    os.fsync(fh.fileno())
os.rename(tmp_req, req)
dfd = os.open(os.path.dirname(req), os.O_RDONLY)
os.fsync(dfd)
os.close(dfd)
say("requested " + ", ".join(e["key"] + " " + chosen[e["key"]] for e in a["entries"]))

for e in a["entries"]:
    dest = e["dest"]
    new = dest + ".link-new"
    if os.path.lexists(new):
        os.unlink(new)
    os.symlink(chosen[e["key"]], new)
    if os.path.isdir(dest) and not os.path.islink(dest):
        os.rename(dest, dest + ".v-old-" + str(os.getpid()))
    os.rename(new, dest)

for e in a["entries"]:
    dest, key = e["dest"], e["key"]
    parent, base = os.path.dirname(dest), os.path.basename(dest)
    vers = [n for n in os.listdir(parent) if n.startswith(base + ".v-") and not n.endswith(".hold")
            and ".tmp-" not in n and os.path.isdir(os.path.join(parent, n)) and not os.path.islink(os.path.join(parent, n))]
    vers.sort(key=lambda n: os.path.getmtime(os.path.join(parent, n)), reverse=True)
    others = [n for n in vers if n != chosen[key]]
    unverified = [n for n in others if not record(os.path.join(parent, n))]
    verified = [n for n in others if n not in unverified]
    for n in unverified + verified[a["keep"] - 1:]:
        remove_free(os.path.join(parent, n))
finish(0)
"""


def is_under(p, root):
    try:
        Path(p).relative_to(root)
        return True
    except ValueError:
        return False


def data_files(root, data):
    data = data.resolve(strict=True)
    if not is_under(data, root):
        sys.exit(f"{data} is outside the install {root}")
    out = []
    for dirpath, dirnames, filenames in os.walk(data):
        d = Path(dirpath)
        if d == data:
            dirnames[:] = [n for n in dirnames if n not in LEFT_OUT]
        dirnames.sort()
        for n in dirnames:
            r = (d / n).resolve()
            if not is_under(r, data):
                sys.exit(f"{d / n} resolves to {r}, outside {data}")
        for n in sorted(filenames):
            f = d / n
            r = f.resolve(strict=True)
            if not is_under(r, data) or not stat.S_ISREG(os.stat(r).st_mode):
                sys.exit(f"{f} resolves to {r}: not a regular file inside {data}")
            out.append((r, (d / n).relative_to(data).as_posix()))
    return out


def file_sha256(f):
    h = hashlib.sha256()
    with open(f, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def build_stamp(data_dir: Path) -> str:
    managed = data_dir / "Managed"
    files = {f"{paths.DATA_DIR_NAME}/Managed/{f.name}": file_sha256(f) for f in sorted(managed.glob("*.dll"))}
    stamp = hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()[:12]
    return f"player {stamp}"


def slim(files, pack_dir, build_name):
    pack_dir = Path(pack_dir)
    try:
        staging = json.loads((pack_dir / "staging.json").read_text(encoding="utf-8"))
        m, digests = subst.verify_pack(pack_dir / "manifest.bin")
        required = (pack_dir / subst.REQUIRED_NAME).read_text(encoding="ascii").strip()
    except (OSError, ValueError, subst.SubstError) as e:
        sys.exit(f"the texture pack in {pack_dir} isn't usable ({e}): run tools/textures/build_pack.py, or stage --full")
    if m.build != build_name or staging.get("build") != build_name:
        sys.exit(f"the texture pack is for {m.build!r}, the install is {build_name!r}: build the pack again")
    if staging.get("manifest_sha256") != digests["manifest.bin"] or required != digests["manifest.bin"]:
        sys.exit("the texture pack's staging.json or required marker is from another pack: build the pack again")
    recorded = staging["files"]
    top = {name.lower(): f for f, name in files if "/" not in name}
    other = sorted(set(top) ^ set(recorded))
    if other:
        sys.exit(f"the data's files aren't the ones the texture pack was built from ({', '.join(other[:5])}): "
                 "build the pack again")
    with ThreadPoolExecutor(max_workers=6) as pool:
        digests_now = dict(zip(top, pool.map(file_sha256, top.values())))
    changed = sorted(k for k, f in top.items()
                     if f.stat().st_size != recorded[k]["size"] or digests_now[k] != recorded[k]["sha256"])
    if changed:
        sys.exit(f"{', '.join(changed[:5])} changed since the texture pack was built: build the pack again")
    leave = set(staging.get("streams", [])) | set(staging.get("video", []))
    out = [(f, name) for f, name in files if name.lower() not in leave]
    left_out = sum(top[k].stat().st_size for k in leave if k in top)
    if any(n.lower().startswith(TEXTURES_DIR + "/") or n.lower() == subst.REQUIRED_NAME for _, n in files):
        sys.exit(f"the game's data already has a {TEXTURES_DIR} folder or {subst.REQUIRED_NAME}")
    pack = [((pack_dir / n).resolve(strict=True), f"{TEXTURES_DIR}/{n}") for n, _ in m.containers]
    pack.append(((pack_dir / "manifest.bin").resolve(strict=True), f"{TEXTURES_DIR}/manifest.bin"))
    pack.append(((pack_dir / subst.REQUIRED_NAME).resolve(strict=True), subst.REQUIRED_NAME))
    out += pack
    total_of = lambda lst: sum(f.stat().st_size for f, _ in lst)  # noqa: E731
    return out, {"before": total_of(files), "after": total_of(out), "left_out": left_out, "pack": total_of(pack),
                 "textures": len(m.textures)}


def write_local(files, folder):
    folder = Path(folder).resolve()
    if not is_under(folder, (REPO / "work").resolve()) or folder.exists():
        sys.exit(f"--local takes a new folder under {REPO / 'work'}: {folder}")
    for f, name in files:
        dst = folder / paths.DATA_DIR_NAME / name
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(f, dst)
    print(f"wrote {len(files)} files to {folder / paths.DATA_DIR_NAME}")


def manifest(files):
    entries = [{"name": name, "size": f.stat().st_size, "sha256": file_sha256(f)} for f, name in files]
    h = hashlib.sha256()
    for e in entries:
        h.update(f"{e['name']}\0{e['size']}\0{e['sha256']}\n".encode("utf-8"))
    return {"digest": h.hexdigest(), "files": entries}


def checked_dest(remote):
    norm = posixpath.normpath(remote)
    if norm != remote or not re.fullmatch(r"/[A-Za-z0-9_./-]+", remote) or ".." in remote.split("/"):
        sys.exit(f"refusing to stage to {remote!r}: not a plain path")
    if not remote.startswith(port_dest() + "/"):
        sys.exit(f"refusing to stage to {remote}: only {port_dest()}/... is this tool's")
    return remote


def remote_dir(vp):
    if not packs.VITA_DIR.fullmatch(vp or "") or not vp.startswith("ux0:"):
        sys.exit(f"the pack's vita.data {vp!r} is not a plain folder on ux0:")
    return checked_dest(f"{ux0()}/{vp[len('ux0:'):]}")


def ssh(command, stdin=None, check=True):
    r = subprocess.run(["ssh", vita_host(), command], input=stdin, capture_output=True)
    if check and r.returncode != 0:
        sys.exit(f"ssh {vita_host()}: exit {r.returncode}: {(r.stdout + r.stderr).decode('utf-8', 'replace').strip()}")
    return r.stdout.decode("utf-8", "replace")


def vita_path(remote):
    return "ux0:" + remote[len(ux0()) + 1:]


def lock_path():
    return f"{vita.remote_base()}/locks/{LOCK_NAME}.lock"


def publish_command(entries, keep=KEEP):
    for e in entries:
        checked_dest(e["dest"])
        if e["key"] not in ("data", "schemas") or not re.fullmatch(r"[0-9a-f]{64}", e["digest"]):
            sys.exit(f"bad publish entry {e}")
        if e["tmp"] and not e["tmp"].startswith(f"{e['dest']}.v-{e['digest'][:16]}.tmp-"):
            sys.exit(f"bad publish entry {e}")
    args = json.dumps({"entries": entries, "keep": keep, "request": request(), "ux0": "ux0:radical-data", "root": dest()})
    return (f"mkdir -p {shlex.quote(vita.remote_base())}/locks && exec flock -w 1800 {shlex.quote(lock_path())} "
            f"python3 -c {shlex.quote(PUBLISH)} {shlex.quote(args)}")


def cleanup_command(tmps):
    return (f"mkdir -p {shlex.quote(vita.remote_base())}/locks && exec flock -w 1800 {shlex.quote(lock_path())} "
            f"rm -rf -- {tmps}")


def on_vita_host(remote, digest):
    q = shlex.quote(f"{remote}.v-{digest[:16]}")
    out = ssh(f"for d in {q} {q}.r????????????; do [ -d \"$d\" ] && [ ! -L \"$d\" ] && "
              f"cat \"$d/{RECORD}\" 2>/dev/null; done; true")
    return digest in out.split()


def destinations(vita_data):
    data_remote = remote_dir(vita_data)
    if not data_remote.endswith("/Data"):
        sys.exit(f"the pack's vita.data {vita_data} doesn't end in /Data: the schemas go beside it")
    return data_remote, checked_dest(posixpath.dirname(data_remote) + "/typetrees")


def pack_vita_data():
    doc = json.loads((REPO / "radical" / "pack.json").read_text(encoding="utf-8"))
    v = doc.get("vita") or {}
    if not v.get("data"):
        sys.exit("radical/pack.json has no vita.data")
    return v["data"]


def send(files, remote, key, dry_run, force=False):
    remote = checked_dest(remote)
    total = sum(f.stat().st_size for f, _ in files)
    print(f"hashing {len(files)} files, {total / 2**20:.1f} MiB ...", flush=True)
    m = manifest(files)
    want = m["digest"]
    entry = {"key": key, "dest": remote, "digest": want, "tmp": ""}
    if not force and on_vita_host(remote, want):
        print(f"{len(files)} files, {total / 2**20:.1f} MiB: already on {vita_host()}:{remote}.v-{want[:16]}")
        return None if dry_run else entry
    print(f"{len(files)} files, {total / 2**20:.1f} MiB -> {vita_host()}:{remote} (sha256 {want[:16]})", flush=True)
    if dry_run:
        return None
    version = f"{remote}.v-{want[:16]}"
    tmp = f"{version}.tmp-{secrets.token_hex(6)}"
    proc = subprocess.Popen(["ssh", vita_host(), f"mkdir -p {shlex.quote(tmp)} && tar xzf - -C {shlex.quote(tmp)}"],
                            stdin=subprocess.PIPE)
    with tarfile.open(fileobj=proc.stdin, mode="w|gz", compresslevel=1) as tar:
        for f, name in files:
            tar.add(str(f), arcname=name, recursive=False)
        data = json.dumps(m).encode("utf-8")
        info = tarfile.TarInfo(MANIFEST)
        info.size = len(data)
        tar.addfile(info, io.BytesIO(data))
    proc.stdin.close()
    if proc.wait() != 0:
        ssh(f"rm -rf {shlex.quote(tmp)}", check=False)
        sys.exit(f"ssh {vita_host()}: the copy failed (exit {proc.returncode})")
    r = subprocess.run(["ssh", vita_host(), f"python3 -c {shlex.quote(VERIFY)} {shlex.quote(tmp)}"])
    if r.returncode != 0:
        ssh(f"rm -rf {shlex.quote(tmp)}", check=False)
        sys.exit(f"the copy on {vita_host()} didn't verify; nothing was replaced")
    entry["tmp"] = tmp
    return entry


def publish(entries, keep=KEEP):
    r = subprocess.run(["ssh", vita_host(), publish_command(entries, keep)], capture_output=True)
    text = (r.stdout + r.stderr).decode("utf-8", "replace").strip()
    if text:
        print(text)
    if r.returncode != 0:
        tmps = " ".join(shlex.quote(e["tmp"]) for e in entries if e["tmp"])
        if tmps:
            ssh(cleanup_command(tmps), check=False)
        sys.exit(f"ssh {vita_host()}: the publish failed (exit {r.returncode}); the stage request is as it was")


# ---- PS Vita console staging (--console HOST) ----
CONSOLE_MARGIN = 256 << 20
CONSOLE_CLUSTER = 128 << 10
CONSOLE_PARTS = ("data", "schemas")
CONSOLE_OWNER = "mrb-radical scripts/vita/stage_data.py"
LOCK_RECEIPTS = ("RADICAL_LOCKS", "RUB_LOCKS")
CONSOLE_PORT_DEST = "ux0:radical-data/mrb"


def console_destinations(vita_data):
    data = vita_data or ""
    if not packs.VITA_DIR.fullmatch(data) or not data.startswith(CONSOLE_PORT_DEST + "/") or ".." in data.split("/"):
        sys.exit(f"the pack's vita.data {data!r} is not a plain folder in {CONSOLE_PORT_DEST}/")
    if not data.endswith("/Data"):
        sys.exit(f"the pack's vita.data {data} doesn't end in /Data: the schemas go beside it")
    return data, posixpath.dirname(data) + "/typetrees"


@functools.lru_cache(maxsize=None)
def console_device():
    f = RADICAL / "tools" / "vita-console" / "device.py"
    if not f.is_file():
        sys.exit(f"{RADICAL} has no tools/vita-console/device.py")
    spec = importlib.util.spec_from_file_location("radical_vita_console_device", f)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def lock_command(holder, wait=3600):
    f = RADICAL / "tools" / "vita-console" / "lock.py"
    return [sys.executable, "-I", str(f), "run", "vita-device", holder, "--wait", str(wait), "--"]


def inside_lock():
    return any("vita-device" in (os.environ.get(v) or "").split(",") for v in LOCK_RECEIPTS)


def console_lock_env(host):
    device = console_device()
    try:
        return device.wrapper_env(host)
    except device.Failed as e:
        sys.exit(str(e))


def console_tree(c, folder, rel=""):
    out = {}
    device = console_device()
    for name, is_dir, size in c.listing(f"{folder}/{rel}" if rel else folder) or []:
        if not device.plain_name(name):
            sys.exit(f"{folder}/{rel}: non-plain name from console: {name!r}")
        sub = f"{rel}/{name}" if rel else name
        if is_dir:
            out.update(console_tree(c, folder, sub))
        else:
            out[sub] = size
    return out


def console_upload(c, files, folder, sizes):
    made, sent, total, t0, shown = set(), 0, sum(sizes[n] for _, n in files), time.time(), 0
    for f, name in files:
        parent = posixpath.dirname(name)
        if parent not in made:
            c.mkdirs(f"{folder}/{parent}" if parent else folder)
            made.add(parent)
        for attempt in (1, 2):
            try:
                c.put(f, f"{folder}/{name}", blocksize=1 << 20)
                break
            except (OSError, EOFError, ftplib.Error) as e:
                if attempt == 2:
                    sys.exit(f"sending {name} to {c.host} failed twice: {e}")
                c.close()
        sent += sizes[name]
        if sent - shown >= 64 << 20 or sent == total:
            shown = sent
            dt = max(time.time() - t0, 0.001)
            print(f"  {sent / 2**20:.0f} of {total / 2**20:.0f} MiB ({sent / 2**20 / dt:.2f} MiB/s)", flush=True)


def console_check(m, tree_hashes, manifest_bytes):
    want = {e["name"]: e for e in m["files"]}
    have = dict(tree_hashes)
    meta = have.pop(MANIFEST, None)
    for own in (RECORD, console_device().OWNER_FILE):
        have.pop(own, None)
    bad = sorted(set(have) ^ set(want))
    for name, e in want.items():
        if name in have and have[name] != (e["size"], e["sha256"]):
            bad.append(name)
    if meta != (len(manifest_bytes), hashlib.sha256(manifest_bytes).hexdigest()):
        bad.append(MANIFEST)
    return bad


def console_staged(c, dest_dir, m, dry_run):
    want = {e["name"]: e for e in m["files"]}
    tree = console_tree(c, dest_dir)
    for own in (RECORD, MANIFEST, console_device().OWNER_FILE):
        tree.pop(own, None)
    differ = sorted(n for n in set(tree) | set(want) if tree.get(n) != (want[n]["size"] if n in want else None))
    if differ:
        return False, f"{len(differ)} files missing, extra or different size ({', '.join(differ[:5])})"
    if dry_run:
        return True, ""
    key = [n for n in want if n == subst.REQUIRED_NAME or n.startswith(TEXTURES_DIR + "/")]
    if key:
        hashes, _, _ = c.hash(f"{dest_dir}/{TEXTURES_DIR}")
        have = {f"{TEXTURES_DIR}/{n}": v for n, v in hashes.items()}
        if subst.REQUIRED_NAME in want:
            marker = c.get_or_none(f"{dest_dir}/{subst.REQUIRED_NAME}") or b""
            have[subst.REQUIRED_NAME] = (len(marker), hashlib.sha256(marker).hexdigest())
    else:
        have, _, _ = c.hash(dest_dir)
        key = list(want)
    bad = sorted(n for n in key if have.get(n) != (want[n]["size"], want[n]["sha256"]))
    if bad:
        return False, f"{len(bad)} files' SHA-256 differ ({', '.join(bad[:5])})"
    return True, ""


def console_send(c, files, dest_dir, dry_run, force=False, keep=KEEP):
    device = console_device()
    total = sum(f.stat().st_size for f, _ in files)
    print(f"hashing {len(files)} files, {total / 2**20:.1f} MiB ...", flush=True)
    m = manifest(files)
    want = m["digest"]
    if c is None:
        print(f"{len(files)} files, {total / 2**20:.1f} MiB -> {dest_dir} (version {want[:16]}); dry run, local")
        return
    have = (c.get_or_none(f"{dest_dir}/{RECORD}") or b"").decode("utf-8", "replace").strip()
    if have == want and not force:
        ok, why = console_staged(c, dest_dir, m, dry_run)
        if ok:
            print(f"{len(files)} files, {total / 2**20:.1f} MiB: already on {c.host}:{dest_dir} (sha256 {want[:16]})")
            return
        print(f"{c.host}:{dest_dir} names this version but failed check: {why}; re-staging")
    tmp = f"{dest_dir}.v-{want[:16]}.tmp-console"
    sizes = {e["name"]: e["size"] for e in m["files"]}
    there = console_tree(c, tmp)
    todo = [(f, n) for f, n in files if there.get(n) != sizes[n]]
    need = sum(sizes[n] for _, n in todo) + CONSOLE_CLUSTER * len(todo) + CONSOLE_MARGIN
    if dry_run:
        print(f"{len(files)} files, {total / 2**20:.1f} MiB -> {c.host}:{dest_dir}; needs {need / 2**20:.0f} MiB (dry run)")
        return
    mx, free, how = c.df("ux0:")
    print(f"{len(files)} files, {total / 2**20:.1f} MiB -> {c.host}:{dest_dir}; ux0: {free / 2**20:.0f} MiB free of "
          f"{mx / 2**30:.1f} GiB ({how}), needs {need / 2**20:.0f}")
    if free < need:
        sys.exit(f"not enough room on {c.host}'s ux0: {free / 2**20:.0f} MiB free, {need / 2**20:.0f} MiB needed")
    c.mkdirs(tmp)
    c.put_bytes(device.owner_marker(CONSOLE_OWNER, want), f"{tmp}/{device.OWNER_FILE}")
    console_upload(c, todo, tmp, sizes)
    meta = json.dumps(m).encode("utf-8")
    c.put_bytes(meta, f"{tmp}/{MANIFEST}")
    seconds = int(total / (2 << 20)) + 600
    for attempt in (1, 2):
        hashes, _, secs = c.hash(tmp, seconds=seconds)
        bad = console_check(m, hashes, meta)
        print(f"  hashed on console: {len(hashes)} files in {secs:.1f} s; {len(bad)} differ")
        if not bad:
            break
        if attempt == 2:
            device.remove_tree(c, tmp)
            sys.exit(f"copy on {c.host} failed verification ({', '.join(bad[:10])}); removed")
        by_name = {n: f for f, n in files}
        for name in bad:
            if name in by_name or name == MANIFEST:
                continue
            if not all(device.plain_name(p) for p in name.split("/")):
                sys.exit(f"{tmp}: non-plain name from agent: {name!r}")
            c.remove(f"{tmp}/{name}")
        console_upload(c, [(by_name[n], n) for n in bad if n in by_name], tmp, sizes)
        if MANIFEST in bad:
            c.put_bytes(meta, f"{tmp}/{MANIFEST}")
    c.put_bytes((want + "\n").encode(), f"{tmp}/{RECORD}")
    try:
        device.publish(c, dest_dir, tmp, want, RECORD, CONSOLE_OWNER, keep)
    except device.Failed as e:
        sys.exit(f"{c.host}: {e}")


def first_use_files(given, disabled):
    """(file, name in data) for Radical's first-use list (docs/first-use.md; tools/first_use_list.py)."""
    if disabled:
        return []
    table = Path(given) if given else DEFAULT_FIRST_USE
    if not table.is_file():
        if given:
            sys.exit(f"no first-use list at {table}")
        print(f"no first-use list at {table} (tools/first_use_list.py makes it): first uses load on visible frames")
        return []
    return [(table.resolve(strict=True), FIRST_USE_NAME)]


def console_args(a):
    out = ["--console", a.console, "--keep", str(a.keep)]
    if a.schemas:
        out += ["--schemas", str(Path(a.schemas).resolve())]
    if a.game:
        out += ["--game", str(Path(a.game).resolve())]
    out += ["--full"] if a.full else ["--texture-pack", str(Path(a.texture_pack).resolve())]
    if a.first_use:
        out += ["--first-use", str(Path(a.first_use).resolve())]
    if a.no_first_use:
        out.append("--no-first-use")
    for flag, on in (("--dry-run", a.dry_run), ("--probe", a.probe), ("--force", a.force)):
        if on:
            out.append(flag)
    return out


def console_main(a):
    if inside_lock() or (a.dry_run and not a.probe):
        return False
    env = console_lock_env(a.console)
    for part in [a.only] if a.only else CONSOLE_PARTS:
        cmd = lock_command(f"mrb-radical stage_data: {part} to {a.console}")
        cmd += [sys.executable, "-I", str(Path(__file__).resolve())] + console_args(a) + ["--only", part]
        rc = subprocess.run(cmd, env=env).returncode
        if rc != 0:
            sys.exit(f"staging {part} to {a.console} failed (exit {rc})")
    return True


def console_stage(a, parts):
    device = console_device()
    c = None
    if not a.dry_run or a.probe:
        try:
            c = device.Console(a.console)
            if not a.dry_run:
                device.reconcile(c)
        except device.Failed as e:
            sys.exit(f"{a.console}: {e}")
    try:
        for files, remote in parts:
            console_send(c, files, remote, a.dry_run, a.force, a.keep)
    except device.Failed as e:
        sys.exit(f"{a.console}: {e}")
    finally:
        if c is not None:
            c.close()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], allow_abbrev=False)
    ap.add_argument("--console", metavar="HOST", help="stage to a PS Vita console instead of the Vita host")
    ap.add_argument("--only", choices=CONSOLE_PARTS, help=argparse.SUPPRESS)
    ap.add_argument("--probe", action="store_true")
    ap.add_argument("--game", help="Unity 6 player folder (default: MRB_PLAYER or work/build/player)")
    ap.add_argument("--schemas", help="Radical's type-tree schemas folder (default: <Radical>/work/typetrees)")
    ap.add_argument("--texture-pack", type=Path, default=TEXTURE_PACK,
                    help="texture substitution pack folder from tools/textures/build_pack.py")
    ap.add_argument("--first-use", type=Path,
                    help="Radical first-use list (default: radical/vita/radical-first-use.txt from tools/first_use_list.py)")
    ap.add_argument("--no-first-use", action="store_true", help="omit radical-first-use.txt from staged data")
    ap.add_argument("--full", action="store_true", help="stage full data without texture substitution pack")
    ap.add_argument("--local", type=Path, help="write staged data locally under work/")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--keep", type=int, default=KEEP)
    a = ap.parse_args(argv)
    if a.keep < 1:
        sys.exit("--keep must be at least 1")
    if a.only and not a.console:
        sys.exit("--only is for --console")
    if a.probe and not (a.console and a.dry_run):
        sys.exit("--probe is for --console --dry-run")
    if a.console and a.local:
        sys.exit("--local and --console don't go together")
    if a.console and not inside_lock():
        console_lock_env(a.console)

    vita_data = pack_vita_data()
    data_remote, schemas_remote = console_destinations(vita_data) if a.console else destinations(vita_data)
    game = Path(a.game).resolve(strict=True) if a.game else port_build.player()
    data_dir = game / paths.DATA_DIR_NAME
    build_name = build_stamp(data_dir)
    print(f"build identity: {build_name} ({game})")

    files = None if a.only == "schemas" else data_files(game, data_dir)
    mib = lambda n: f"{n / 2**20:.1f} MiB"  # noqa: E731
    if files is None:
        pass
    elif a.full:
        print(f"full data, no texture pack: {mib(sum(f.stat().st_size for f, _ in files))}")
    else:
        files, sizes = slim(files, a.texture_pack, build_name)
        print(f"slim data: {mib(sizes['after'])}, from {mib(sizes['before'])}: {mib(sizes['left_out'])} of stream "
              f"files left out, texture pack {mib(sizes['pack'])} ({sizes['textures']} textures) in")

    if files is not None:
        extras = first_use_files(a.first_use, a.no_first_use)
        if extras:
            if any(n.lower() == FIRST_USE_NAME for _, n in files):
                sys.exit(f"the game's data already has {FIRST_USE_NAME}")
            files.extend(extras)
            print(f"first-use list: {extras[0][0]} ({extras[0][0].stat().st_size / 1024:.1f} KiB)")

    if a.local:
        write_local(files, a.local)
        return 0

    schemas = Path(a.schemas) if a.schemas else RADICAL / "work" / "typetrees"
    schema_files = []
    for ver in SCHEMAS:
        f = schemas / f"{ver}.bin"
        if not f.is_file():
            sys.exit(f"no schema {f}: generate it with Radical's tools/typetrees/gen_schema.py {ver}")
        schema_files.append((f.resolve(strict=True), f.name))

    if a.console:
        if console_main(a):
            return 0
        parts = {"data": (files, data_remote), "schemas": (schema_files, schemas_remote)}
        console_stage(a, [parts[k] for k in CONSOLE_PARTS if k == a.only or not a.only])
        return 0

    entries = [send(schema_files, schemas_remote, "schemas", a.dry_run, a.force),
               send(files, data_remote, "data", a.dry_run, a.force)]
    if a.dry_run:
        return 0
    entries = [entries[1], entries[0]]
    publish(entries, a.keep)
    return 0


if __name__ == "__main__":
    sys.exit(main())
