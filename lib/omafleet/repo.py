"""The fleet repo: a private git repo the user owns, cloned under ~/.local/share/omafleet."""

import json
import re
import shutil
import tarfile
import tempfile
from pathlib import Path

from . import facts, util
from .util import Fail, run

BUNDLE = ["baseline.json", "fleet.toml", "packages-ignore.txt", "files", "machines", "keys"]
GIT_ENV = {"GIT_TERMINAL_PROMPT": "0"}


def git(*args, repo=None, timeout=180):
    return run(["git", "-C", str(repo or util.REPO_DIR)] + list(args), env=GIT_ENV, timeout=timeout)


def exists():
    return (util.REPO_DIR / ".git").exists()


def remote_url():
    code, out, _ = git("remote", "get-url", "origin")
    return out.strip() if code == 0 else ""


def https_form(url):
    """An anonymous https URL for the same repo, or '' when the remote is not a network host."""
    m = re.match(r"^https?://(?:[^/@]+@)?([^/]+)/(.+)$", url)
    if m:
        return f"https://{m.group(1)}/{m.group(2)}"
    m = re.match(r"^ssh://(?:[^/@]+@)?([^/:]+)(?::\d+)?/(.+)$", url)
    if m:
        return f"https://{m.group(1)}/{m.group(2)}"
    m = re.match(r"^(?:[^/@]+@)?([A-Za-z0-9.-]+):(?!/)(.+)$", url)
    if m and not url.startswith(("/", ".")):
        return f"https://{m.group(1)}/{m.group(2)}"
    return ""


def visibility(url):
    """'local', 'private', 'public' or 'unknown'.

    A repo anyone can read without credentials is public. The probe uses no
    stored credentials, config or URL rewrites, so it sees what a stranger sees.
    """
    probe = https_form(url)
    if not probe:
        return "local"
    env = {"GIT_TERMINAL_PROMPT": "0", "GIT_ASKPASS": "/bin/true", "SSH_ASKPASS": "/bin/true",
           "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"}
    code, _, err = run(["git", "-c", "credential.helper=", "ls-remote", "--heads", "--", probe],
                       env=env, timeout=30)
    if code == 0:
        return "public"
    low = err.lower()
    if any(s in low for s in ("authentication", "could not read username", "terminal prompts disabled",
                              "not found", "403", "401", "permission denied", "access denied")):
        return "private"
    return "unknown"


def require_private(url, machine):
    v = visibility(url)
    if v == "public":
        raise Fail(f"{url} is readable by anyone. The fleet repo must be private; "
                   "make it private (or use another repo) and try again.")
    if v == "unknown" and not (machine and machine.trust_remote_private):
        raise Fail(f"could not confirm that {url} is private (offline, or a host omafleet cannot probe). "
                   "Nothing was pushed. Try again online, or for a self-hosted server set "
                   "trust_remote_private = true in ~/.config/omafleet/machine.toml.")
    return v


def init(url, machine):
    util.DATA_DIR.mkdir(parents=True, exist_ok=True)
    if exists():
        if url and not remote_url():
            require_private(url, machine)
            git("remote", "add", "origin", url)
            return "remote added"
        if url and remote_url() != url:
            raise Fail(f"the fleet repo already points at {remote_url()}; change it with: "
                       f"git -C {util.collapse(util.REPO_DIR)} remote set-url origin <url>")
        return "already set up"
    if url:
        code = run(["omarchy-git-url-check", url])[0]
        if code not in (0, 127):
            raise Fail(f"{url} is not a plain git URL")
        require_private(url, machine)
        code, _, err = run(["git", "clone", "--", url, str(util.REPO_DIR)], env=GIT_ENV, timeout=300)
        if code != 0:
            raise Fail(f"could not clone {url}: {util.clean(err.strip())}")
        return "cloned"
    code, _, err = run(["git", "init", "-b", "main", str(util.REPO_DIR)])
    if code != 0:
        raise Fail(f"git init failed: {util.clean(err.strip())}")
    return "created (no remote yet)"


def pull():
    """Bring in other machines' changes. Returns a note for the user, or ''."""
    if not exists():
        raise Fail("no fleet repo yet; run: omafleet init [git-url]")
    if not remote_url():
        return ""
    code, _, err = git("fetch", "origin")
    if code != 0:
        return "could not reach the fleet repo; using the copy already on this machine"
    if git("rev-parse", "--verify", "-q", "FETCH_HEAD")[0] != 0:
        return ""
    if git("rev-parse", "--verify", "-q", "HEAD")[0] != 0:
        code, _, err = git("reset", "--hard", "FETCH_HEAD")
    else:
        code, _, err = git("rebase", "--autostash", "FETCH_HEAD")
        if code != 0:
            git("rebase", "--abort")
            raise Fail("this machine's fleet repo and the remote have conflicting changes. "
                       f"Resolve them in {util.collapse(util.REPO_DIR)} with git, then run the command again.")
    return ""


def commit(message):
    git("add", "-A", "--", *[b for b in BUNDLE if (util.REPO_DIR / b).exists()])
    if git("diff", "--cached", "--quiet")[0] == 0:
        return False
    ident = []
    if git("config", "user.email")[0] != 0:
        ident = ["-c", "user.name=omafleet", "-c", "user.email=omafleet@localhost"]
    code, _, err = git(*ident, "commit", "-q", "-m", message)
    if code != 0:
        raise Fail(f"git commit failed: {util.clean(err.strip())}")
    return True


def push(machine):
    """Push after confirming the remote is private. Returns a note for the user."""
    url = remote_url()
    if not url:
        return "saved on this machine only (no remote; add one with: omafleet init <git-url>)"
    require_private(url, machine)
    for attempt in (1, 2):
        code, _, err = git("push", "-u", "origin", "HEAD")
        if code == 0:
            return f"pushed to {url}"
        if attempt == 1:
            pull()
    raise Fail(f"git push failed: {util.clean(err.strip())}")


def export(out):
    if not (util.REPO_DIR / "baseline.json").is_file():
        raise Fail("no baseline to export; run: omafleet baseline")
    out = Path(out).expanduser()
    with tarfile.open(out, "w:gz") as tar:
        for name in BUNDLE:
            p = util.REPO_DIR / name
            if p.exists():
                tar.add(p, arcname=name, filter=lambda ti: None if ti.issym() or ti.islnk() else ti)
    out.chmod(0o600)
    return out


def unpack(bundle):
    """Extract an export into a private temp dir and return it."""
    bundle = Path(bundle).expanduser()
    if not bundle.is_file():
        raise Fail(f"{bundle}: no such file")
    (util.DATA_DIR / "tmp").mkdir(parents=True, exist_ok=True)
    dest = Path(tempfile.mkdtemp(prefix="import-", dir=util.DATA_DIR / "tmp"))
    try:
        with tarfile.open(bundle, "r:gz") as tar:
            members = [m for m in tar.getmembers() if m.name.split("/")[0] in BUNDLE]
            if len(members) > 50000:
                raise Fail("bundle has too many files")
            tar.extractall(dest, members=members, filter="data")
    except (tarfile.TarError, OSError) as e:
        shutil.rmtree(dest, ignore_errors=True)
        raise Fail(f"{bundle} is not an omafleet export: {e}")
    return dest


def read_snapshots(src):
    snaps = []
    d = Path(src) / "machines"
    for f in sorted(d.glob("*.json"))[:200] if d.is_dir() else []:
        try:
            s = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        if (isinstance(s, dict) and isinstance(s.get("machine"), str) and util.NAME_RE.match(s["machine"])
                and isinstance(s.get("status"), dict)):
            s["status"] = {str(k): str(v) for k, v in s["status"].items()}
            for k in ("when", "omarchy", "baseline_captured"):
                s[k] = util.clean(s.get(k, ""), 40)
            s["facts"] = facts.sanitize(s.get("facts"))
            ls = s.get("last_sync")
            s["last_sync"] = ({"when": util.clean(ls.get("when", ""), 40), "by": ls["by"]}
                              if isinstance(ls, dict) and isinstance(ls.get("by"), str) and util.NAME_RE.match(ls["by"]) else None)
            s["tags"] = [util.clean(t, 32) for t in s.get("tags", [])[:16] if isinstance(t, str)] if isinstance(s.get("tags"), list) else []
            snaps.append(s)
    return snaps


def write_snapshot(snap):
    d = util.REPO_DIR / "machines"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{snap['machine']}.json").write_text(json.dumps(snap, indent=1, sort_keys=True) + "\n")
