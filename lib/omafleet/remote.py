"""Drive other fleet machines over plain SSH (Tailscale when present). No daemon, no open port."""

import os
import re
import shlex
from pathlib import Path

from . import facts, util
from .util import Fail, call, run

KEY = util.HOME / ".ssh/omafleet_ed25519"
AUTHORIZED = util.HOME / ".ssh/authorized_keys"
REMOTE_CLI = ".local/bin/omafleet"   # relative to the remote home, where ssh starts
TARGET_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9._@:-]{0,253}$")
PUBKEY_RE = re.compile(r"^(ssh-ed25519|ssh-rsa|ecdsa-sha2-nistp(?:256|384|521)) ([A-Za-z0-9+/]{40,}={0,3})(?: ([A-Za-z0-9@._+-]{1,100}))?$")
LOCK = "no-port-forwarding,no-X11-forwarding,no-agent-forwarding"

# What a locked fleet key may run on a target: sub-command -> flags it may carry.
GATE = {
    "import": {"--dry-run": 0, "--choose": 0, "--pushed-by": 1},
    "baseline": {},
    "status": {"--json": 0},
    "checkin": {},
    "whoami": {},
}


def gate_args(original):
    """argv for main() from SSH_ORIGINAL_COMMAND, or raise Fail. Never a shell."""
    try:
        words = shlex.split(original or "")
    except ValueError:
        raise Fail("this key may only run omafleet")
    if len(words) < 2 or os.path.basename(words[0]) != "omafleet" or words[1] not in GATE:
        raise Fail("this key may only run: omafleet " + " | ".join(sorted(GATE)))
    flags, out, i = GATE[words[1]], [words[1]], 2
    while i < len(words):
        w = words[i]
        if w not in flags:
            raise Fail(f"this key may not pass {util.clean(w, 40)} to omafleet {words[1]}")
        out.append(w)
        if flags[w]:
            if i + 1 >= len(words) or not util.NAME_RE.match(words[i + 1]):
                raise Fail(f"{w} needs a machine name")
            out.append(words[i + 1])
            i += 1
        i += 1
    return out


# ------------------------------------------------------------------ discovery

def peers(ts):
    out = []
    for p in (ts.get("Peer") or {}).values() if ts else []:
        if not isinstance(p, dict):
            continue
        ips = [ip for ip in p.get("TailscaleIPs") or [] if isinstance(ip, str)]
        out.append({"host": str(p.get("HostName") or ""), "dns": str(p.get("DNSName") or "").rstrip("."),
                    "ips": ips, "online": bool(p.get("Online")), "os": str(p.get("OS") or ""),
                    "last_seen": util.clean(p.get("LastSeen") or "", 40)})
    return out


def match_peer(name, fact, peer_list):
    ip = fact.get("tailscale_ip")
    for p in peer_list:
        if ip and ip in p["ips"]:
            return p
    wanted = {name.lower(), str(fact.get("hostname", "")).lower()} - {""}
    for p in peer_list:
        if p["host"].lower() in wanted:
            return p
    return None


def target_for(name, fact, peer, machine):
    """The ssh destination for a fleet machine."""
    override = machine.remotes.get(name)
    t = override or (peer and (peer["dns"] or (peer["ips"] or [""])[0])) or fact.get("tailscale_name") or name
    if not TARGET_RE.match(t):
        raise Fail(f"'{util.clean(t, 80)}' is not a usable ssh destination for {name}")
    return t


# ------------------------------------------------------------------------ ssh

def ssh_base(tty):
    cmd = ["ssh", "-o", "ConnectTimeout=8"]
    if tty:
        cmd.append("-t")
    if KEY.is_file():
        cmd += ["-i", str(KEY), "-o", "IdentitiesOnly=yes"]
    return cmd


def remote_call(target, args, tty=True):
    """Run omafleet on the target, attached to this terminal. Returns its exit code."""
    return call(ssh_base(tty) + ["--", target, " ".join([REMOTE_CLI] + [shlex.quote(a) for a in args])])


def remote_capture(target, args, timeout=25):
    cmd = ssh_base(False) + ["-o", "BatchMode=yes", "--", target, " ".join([REMOTE_CLI] + [shlex.quote(a) for a in args])]
    return run(cmd, timeout=timeout)


def shell(target):
    """An ordinary login with your own ssh identity, not the fleet key."""
    return call(["ssh", "--", target])


# ------------------------------------------------------------ a new machine
#
# `omafleet send` sets up a machine that has nothing but Omarchy and Tailscale.
# It logs in the way you would by hand (your own identity, or Tailscale SSH),
# never with the fleet key, and only to a device in your own tailnet.

PLUGIN_ID = "io.github.elwoodradley.omafleet"
PLUGIN_URL = "https://github.com/elwoodradley/omarchy-omafleet.git"
PLUGIN_CLI = f".config/omarchy/plugins/{PLUGIN_ID}/bin/omafleet"
INBOX = ".cache/omafleet/incoming.tar.gz"
USER_RE = re.compile(r"^[a-z_][a-z0-9_-]{0,31}$")


def new_ssh(target, script, tty=False):
    return (["ssh", "-o", "ConnectTimeout=10", "-o", "StrictHostKeyChecking=accept-new"] + (["-t"] if tty else [])
            + ["--", target, script])


def new_run(target, script, tty=False):
    """Run a fixed script on the new machine, attached to this terminal."""
    return call(new_ssh(target, script, tty))


def new_capture(target, script, timeout=30):
    return run(new_ssh(target, script), timeout=timeout)


def new_upload(target, bundle):
    import subprocess
    script = f"umask 077; mkdir -p {os.path.dirname(INBOX)} && cat > {INBOX}"
    with open(bundle, "rb") as fh:
        return subprocess.run(new_ssh(target, script), stdin=fh, env=util._env()).returncode


REPO_KEY = ".ssh/omafleet_repo_ed25519"
REPO_SSH = f"ssh -i ~/{REPO_KEY} -o IdentitiesOnly=yes -o StrictHostKeyChecking=accept-new"
GITHUB_RE = re.compile(r"^(?:git@github\.com:|ssh://git@github\.com/|https://github\.com/)([A-Za-z0-9][A-Za-z0-9-]{0,38})/([A-Za-z0-9._-]{1,100}?)(?:\.git)?/?$")


def github_repo(url):
    """'owner/name' when the fleet remote is on GitHub, else ''."""
    m = GITHUB_RE.match(url or "")
    return f"{m.group(1)}/{m.group(2)}" if m else ""


def gh_ready():
    return util.have("gh") and run(["gh", "auth", "status"], timeout=20)[0] == 0


def new_repo_key(target):
    """Create (once) a key on the new machine that is only for the fleet repo. Returns its public line or ''."""
    script = (f"mkdir -p -m 700 .ssh && {{ [ -f {REPO_KEY} ] || ssh-keygen -q -t ed25519 -N '' "
              f"-C omafleet-repo -f {REPO_KEY}; }} && cat {REPO_KEY}.pub")
    code, out, _ = new_capture(target, script)
    line = out.strip().splitlines()[-1] if code == 0 and out.strip() else ""
    return line if PUBKEY_RE.match(line) else ""


def grant_repo_key(slug, pubkey, title):
    """Add that key to the fleet repo, and nothing else, as a deploy key. True when it is in place."""
    import tempfile
    with tempfile.NamedTemporaryFile("w", suffix=".pub", delete=False) as fh:
        fh.write(pubkey + "\n")
    try:
        code, _, err = run(["gh", "repo", "deploy-key", "add", fh.name, "-R", slug, "-t", title, "-w"], timeout=60)
    finally:
        os.unlink(fh.name)
    return code == 0 or "already in use" in err


def new_candidates(ts, known):
    """Online Linux devices in this tailnet that are not fleet machines yet."""
    taken = {k.lower() for k in known}
    return [p for p in peers(ts) if p["online"] and p["os"].lower() == "linux" and p["dns"]
            and p["host"].lower() not in taken and TARGET_RE.match(p["dns"])]


# ----------------------------------------------------------------------- keys

def ensure_key(machine):
    """Create this fleet's dedicated key if missing. Returns the public key line."""
    pub = KEY.with_name(KEY.name + ".pub")
    if not KEY.exists():
        KEY.parent.mkdir(mode=0o700, exist_ok=True)
        code, _, err = run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", f"omafleet@{machine.name}", "-f", str(KEY)])
        if code != 0:
            raise Fail(f"ssh-keygen failed: {util.clean(err.strip())}")
    try:
        line = pub.read_text().strip()
    except OSError:
        raise Fail(f"{util.collapse(pub)} is missing; remove {util.collapse(KEY)} and run omafleet ssh-key again")
    if not PUBKEY_RE.match(line):
        raise Fail(f"{util.collapse(pub)} does not look like a public key")
    return line


def fingerprint(pubkey_line):
    code, out, _ = run(["ssh-keygen", "-lf", "-"], input=pubkey_line + "\n")
    return out.strip() if code == 0 else ""


def authorize(pubkey_line, locked=True):
    """Add the key to authorized_keys. Locked keys can only run omafleet's gate."""
    m = PUBKEY_RE.match(pubkey_line.strip())
    if not m:
        raise Fail("that is not a single ssh public key line")
    kind, blob = m.group(1), m.group(2)
    AUTHORIZED.parent.mkdir(mode=0o700, exist_ok=True)
    try:
        existing = AUTHORIZED.read_text()
    except FileNotFoundError:
        existing = ""
    if any(blob in line.split() for line in existing.splitlines()):
        return False
    cli = util.HOME / REMOTE_CLI
    opts = f'command="{cli} ssh-gate",{LOCK} ' if locked else ""
    if locked and ('"' in str(cli) or "\n" in str(cli)):
        raise Fail("this home directory's path cannot be used in a forced command")
    with open(AUTHORIZED, "a") as fh:
        if existing and not existing.endswith("\n"):
            fh.write("\n")
        fh.write(f"{opts}{kind} {blob} {m.group(3) or 'omafleet'}\n")
    AUTHORIZED.chmod(0o600)
    return True
