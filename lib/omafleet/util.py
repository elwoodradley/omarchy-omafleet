"""Shared helpers: paths, subprocess, versions, secrets, validation."""

import fnmatch
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

HOME = Path(os.environ.get("HOME") or Path.home())
CONFIG_DIR = Path(os.environ.get("OMAFLEET_CONFIG") or HOME / ".config/omafleet")
DATA_DIR = Path(os.environ.get("OMAFLEET_DATA") or HOME / ".local/share/omafleet")
REPO_DIR = DATA_DIR / "repo"
BACKUP_DIR = DATA_DIR / "backups"
MACHINE_FILE = CONFIG_DIR / "machine.toml"
PLUGINS_DIR = HOME / ".config/omarchy/plugins"
SHELL_JSON = HOME / ".config/omarchy/shell.json"

VERSION = "0.3.0"
MAX_FILE_BYTES = 1024 * 1024
MAX_ASSET_BYTES = 16 * 1024 * 1024   # theme images and the like
MAX_THEME_BYTES = 64 * 1024 * 1024
MAX_DIR_FILES = 200

NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
PKG_RE = re.compile(r"^[a-z0-9@_+][a-z0-9@._+-]{0,127}$")
PLUGIN_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
UNIT_RE = re.compile(r"^[A-Za-z0-9@._:\\-]{1,200}\.(service|socket|timer|path|target|mount)$")
POLICY_NAME_RE = re.compile(r"^[A-Za-z0-9._-]{1,100}\.json$")
SECTIONS = ["omarchy", "plugins", "packages.repo", "packages.aur", "dotfiles", "system", "services", "browser"]


class Fail(Exception):
    """A problem to show the user and exit on."""


# ---------------------------------------------------------------- processes

def _env(extra=None):
    env = dict(os.environ)
    omarchy_bin = Path(env.get("OMARCHY_PATH") or "/usr/share/omarchy") / "bin"
    parts = env.get("PATH", "/usr/bin").split(":")
    if omarchy_bin.is_dir() and str(omarchy_bin) not in parts:
        env["PATH"] = ":".join(parts + [str(omarchy_bin)])
    env["LC_ALL"] = "C.UTF-8"
    if extra:
        env.update(extra)
    return env


def run(cmd, *, input=None, timeout=120, env=None, cwd=None):
    """Run quietly. Returns (code, stdout, stderr); never raises for a missing tool."""
    try:
        p = subprocess.run(cmd, input=input, capture_output=True, text=True,
                           timeout=timeout, env=_env(env), cwd=cwd)
        return p.returncode, p.stdout, p.stderr
    except FileNotFoundError:
        return 127, "", f"{cmd[0]}: not found"
    except subprocess.TimeoutExpired:
        return 124, "", f"{cmd[0]}: timed out"


def call(cmd, *, env=None, cwd=None):
    """Run attached to the terminal so prompts (sudo, gum, pacman) are visible."""
    try:
        return subprocess.call(cmd, env=_env(env), cwd=cwd)
    except FileNotFoundError:
        return 127
    except KeyboardInterrupt:
        return 130


def have(cmd):
    return shutil.which(cmd, path=_env()["PATH"]) is not None


# ------------------------------------------------------------------- output

TTY = sys.stdout.isatty()
COLORS = {"red": 31, "green": 32, "yellow": 33, "blue": 34, "dim": 2, "bold": 1}


def paint(text, color):
    return f"\033[{COLORS[color]}m{text}\033[0m" if TTY and color in COLORS else text


def say(text=""):
    print(text)


def warn(text):
    print(paint("! " + text, "yellow"), file=sys.stderr)


def clean(text, limit=300):
    """Printable, single-line version of text that came from a file or another machine."""
    s = "".join(ch if ch.isprintable() else "?" for ch in str(text))
    return s if len(s) <= limit else s[: limit - 1] + "…"


# ----------------------------------------------------------------- versions

def vtuple(v):
    nums = re.findall(r"\d+", str(v or "").split("-")[0])
    return tuple(int(n) for n in nums[:4])


def version_ge(have_v, need_v):
    a, b = vtuple(have_v), vtuple(need_v)
    n = max(len(a), len(b))
    return a + (0,) * (n - len(a)) >= b + (0,) * (n - len(b))


# -------------------------------------------------------------------- paths

def expand(path):
    s = str(path)
    if s == "~":
        return HOME
    if s.startswith("~/"):
        return HOME / s[2:]
    return Path(s)


def collapse(path):
    s = str(path)
    h = str(HOME)
    if s == h:
        return "~"
    return "~/" + s[len(h) + 1:] if s.startswith(h + "/") else s


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def inside(path, root):
    try:
        Path(path).resolve().relative_to(Path(root).resolve())
        return True
    except ValueError:
        return False


# ------------------------------------------------------------------ secrets

SECRET_DIRS = [
    "~/.ssh", "~/.gnupg", "~/.pki", "~/.password-store", "~/.local/share/keyrings",
    "~/.aws", "~/.azure", "~/.kube", "~/.docker", "~/.config/gcloud", "~/.config/gh",
    "~/.config/op", "~/.config/1Password", "~/.config/rclone", "~/.config/hey",
    "~/.mozilla", "~/.config/mozilla", "~/.librewolf", "~/.config/librewolf",
    "~/.config/chromium", "~/.config/BraveSoftware", "~/.config/google-chrome",
    "~/.claude", "~/.codex", "~/.local/share/omafleet", "~/.config/omafleet",
]
SECRET_NAMES = [
    ".env", ".env.*", "*.env", "*.pem", "*.key", "*.p12", "*.pfx", "*.kdbx", "*.gpg", "*.asc",
    "id_rsa*", "id_ed25519*", "id_ecdsa*", "id_dsa*", ".netrc", ".pgpass", ".git-credentials",
    "credentials", "credentials.*", "*credential*", "*token*", "*secret*", "*.keyring",
    "auth.json", "hosts.yml",
]
SECRET_CONTENT = re.compile(
    rb"-----BEGIN [A-Z ]*PRIVATE KEY-----"
    rb"|\bgh[pousr]_[A-Za-z0-9]{30,}"
    rb"|\bgithub_pat_[A-Za-z0-9_]{30,}"
    rb"|\bxox[abprs]-[A-Za-z0-9-]{10,}"
    rb"|\bAKIA[0-9A-Z]{16}\b"
    rb"|\bsk-ant-[A-Za-z0-9_-]{20,}"
    rb"|\bsk-[A-Za-z0-9]{40,}"
)
SECRET_KEY = re.compile(r"token|secret|passw(or)?d|api[-_]?key|credential|bearer|private[-_]?key", re.I)

# Packages every machine already has the right version of for its own hardware,
# plus Omarchy's own packages and the base system.
# They never travel unless fleet.toml says packages.include_hardware = true.
HARDWARE_PACKAGES = [
    "linux", "linux-lts", "linux-zen", "linux-hardened", "linux-headers", "linux-*-headers", "linux-firmware*",
    "*-firmware", "*-ucode", "*-dkms", "mesa", "lib32-mesa", "mesa-utils", "vulkan-radeon", "lib32-vulkan-radeon",
    "vulkan-intel", "lib32-vulkan-intel", "vulkan-nouveau", "lib32-vulkan-nouveau", "vulkan-swrast",
    "xf86-video-*", "xf86-input-*", "nvidia*", "lib32-nvidia*", "libva-*-driver", "intel-media-driver",
    "intel-gmmlib", "intel-compute-runtime", "intel-gpu-tools", "vpl-gpu-rt", "onevpl-*", "libvdpau-va-gl",
    "rocm-*", "hip-runtime-amd", "opencl-amd", "opencl-nvidia", "opencl-rusticl-mesa", "cuda*", "broadcom-wl*",
    "lact", "corectrl", "radeontop", "amdgpu_top", "tlp", "tlp-*", "thermald", "throttled", "thinkfan", "tpacpi-bat",
    "fprintd", "libfprint*", "iio-sensor-proxy", "asusctl", "supergfxctl", "framework-*", "fw-ectool*", "t2-*",
    "apple-*", "asahi-*", "limine*", "grub", "refind", "efibootmgr", "mkinitcpio*", "dracut", "plymouth*",
    "snapper", "btrfs-progs", "cryptsetup", "lvm2", "mdadm", "zram-generator", "power-profiles-daemon",
    "omarchy", "omarchy-*", "base", "sudo",
]


def is_hardware(name):
    return any(fnmatch.fnmatch(name, pat) for pat in HARDWARE_PACKAGES)


# What a baseline shares when fleet.toml does not say otherwise: the config
# people expect to follow them. Files that do not exist are skipped.
DEFAULT_DOTFILES = [
    "~/.bashrc", "~/.config/starship.toml",
    "~/.config/alacritty/alacritty.toml", "~/.config/ghostty/config", "~/.config/kitty/kitty.conf", "~/.config/foot/foot.ini",
    "~/.config/hypr/bindings.lua", "~/.config/hypr/looknfeel.lua", "~/.config/hypr/input.lua",
    "~/.config/hypr/bindings.conf", "~/.config/hypr/looknfeel.conf", "~/.config/hypr/input.conf",
    "~/.config/btop/btop.conf", "~/.config/lazygit/config.yml", "~/.config/fastfetch/config.jsonc",
]

# Config that describes one machine's hardware; it stays there unless a rule says otherwise.
MACHINE_LOCAL = ["~/.config/hypr/monitors.lua", "~/.config/hypr/monitors.conf"]


def secret_reason(path):
    """Why this home path must never travel, or None."""
    p = Path(os.path.normpath(str(expand(path))))
    for d in SECRET_DIRS:
        root = expand(d)
        if p == root or root in p.parents:
            return f"inside {d}"
    for pat in SECRET_NAMES:
        if fnmatch.fnmatch(p.name.lower(), pat):
            return f"name matches {pat}"
    return None


def secret_content(data):
    m = SECRET_CONTENT.search(data)
    return "looks like it holds a private key or access token" if m else None


def wants_scrub(path):
    """JSON under ~/.config/omarchy has token-like keys removed before it travels."""
    s = collapse(path)
    return s.startswith("~/.config/omarchy/") and s.endswith(".json")


def _scrub(obj):
    if isinstance(obj, dict):
        return {k: _scrub(v) for k, v in obj.items() if not SECRET_KEY.search(str(k))}
    if isinstance(obj, list):
        return [_scrub(v) for v in obj]
    return obj


def scrub_json(data):
    """Bytes of the JSON with token-like keys removed, normalised; None if not JSON."""
    try:
        obj = json.loads(data.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return None
    return (json.dumps(_scrub(obj), indent=2, ensure_ascii=False) + "\n").encode()


def _restore(base, local):
    if isinstance(base, dict) and isinstance(local, dict):
        out = {k: _restore(v, local.get(k)) for k, v in base.items()}
        for k, v in local.items():
            if k not in base and SECRET_KEY.search(str(k)):
                out[k] = v
        return out
    if isinstance(base, list) and isinstance(local, list):
        by_id = {v["id"]: v for v in local if isinstance(v, dict) and isinstance(v.get("id"), str)}
        out = []
        for i, v in enumerate(base):
            if isinstance(v, dict) and isinstance(v.get("id"), str):
                out.append(_restore(v, by_id.get(v["id"])))
            elif len(base) == len(local):
                out.append(_restore(v, local[i]))
            else:
                out.append(v)
        return out
    return base


def restore_secrets(base_data, local_data):
    """Baseline JSON with this machine's own token-like values put back in place."""
    try:
        base = json.loads(base_data.decode("utf-8"))
        local = json.loads(local_data.decode("utf-8")) if local_data else None
    except (ValueError, UnicodeDecodeError):
        return base_data
    return (json.dumps(_restore(base, local), indent=2, ensure_ascii=False) + "\n").encode()


# ------------------------------------------------------------------ machine

def detect_tags():
    tags = []
    try:
        has_battery = any(Path("/sys/class/power_supply").glob("BAT*"))
    except OSError:
        has_battery = False
    tags.append("laptop" if has_battery else "desktop")
    try:
        cpu = Path("/proc/cpuinfo").read_text(errors="replace")
    except OSError:
        cpu = ""
    if "GenuineIntel" in cpu:
        tags.append("intel")
    elif "AuthenticAMD" in cpu:
        tags.append("amd")
    return tags


def default_name():
    try:
        name = Path("/etc/hostname").read_text().strip()
    except OSError:
        name = ""
    name = re.sub(r"[^A-Za-z0-9._-]", "-", name).strip("-.")
    return name if NAME_RE.match(name or "") else "machine"


class Machine:
    def __init__(self, name, tags=(), hold="", skip=(), trust_remote_private=False, remotes=None):
        self.name = name
        self.tags = [str(t) for t in tags]
        self.hold = str(hold or "")
        self.skip = set(str(s) for s in skip)
        self.trust_remote_private = bool(trust_remote_private)
        self.remotes = {str(k): str(v) for k, v in (remotes or {}).items()}

    @property
    def all_tags(self):
        return set(self.tags) | {self.name}


def load_machine(required=True):
    if not MACHINE_FILE.is_file():
        if required:
            raise Fail("this machine is not set up yet; run: omafleet init")
        return None
    try:
        d = tomllib.loads(MACHINE_FILE.read_text())
    except (OSError, tomllib.TOMLDecodeError) as e:
        raise Fail(f"cannot read {collapse(MACHINE_FILE)}: {e}")
    name = str(d.get("name", ""))
    if not NAME_RE.match(name):
        raise Fail(f"{collapse(MACHINE_FILE)}: 'name' must be letters, digits, dot, dash or underscore")
    tags = d.get("tags", [])
    skip = d.get("skip", [])
    if not isinstance(tags, list) or not isinstance(skip, list):
        raise Fail(f"{collapse(MACHINE_FILE)}: 'tags' and 'skip' must be lists")
    remotes = d.get("remotes", {})
    if not isinstance(remotes, dict):
        raise Fail(f"{collapse(MACHINE_FILE)}: 'remotes' must be a table of machine = \"ssh destination\"")
    return Machine(name, tags, d.get("hold_omarchy_version", ""), skip, d.get("trust_remote_private", False), remotes)


def write_machine(name, tags):
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    MACHINE_FILE.write_text(
        "# omafleet: this machine's profile. It never leaves this machine.\n"
        f"name = {json.dumps(name)}\n"
        f"tags = {json.dumps(list(tags))}\n"
        "\n"
        "# Stay on an older Omarchy on purpose; items that need a newer one wait.\n"
        '# hold_omarchy_version = "4.5"\n'
        "\n"
        "# Items this machine never takes from the baseline, as section:name.\n"
        '# skip = ["packages.repo:steam", "plugins:davedes.netspeed"]\n'
        "skip = []\n"
        "\n"
        "# Only for a self-hosted git server omafleet cannot probe: you vouch the fleet repo is private.\n"
        "# trust_remote_private = true\n"
        "\n"
        "# How to reach another fleet machine over ssh when Tailscale cannot tell (user@host or an ssh config name).\n"
        "# [remotes]\n"
        '# desk = "me@desk.lan"\n'
    )
