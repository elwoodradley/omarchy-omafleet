# omafleet

Keep every Omarchy machine you own matched to one baseline: plugins, packages,
dotfiles, system files, services and browser settings. One machine is the
baseline; the others import from it, skip what they already have, and add what
they are missing.

> **Pre-release.** This is being tested on real machines and is not in the
> Omarchy plugin marketplace yet. Use `omafleet import --dry-run` first.

It is a bar widget plus an `omafleet` command. The widget only looks; every
change happens in a terminal where you see the plan, each diff and any `sudo`
prompt first.

## Install

```bash
omarchy plugin add https://github.com/elwoodradley/omarchy-omafleet.git --enable
~/.config/omarchy/plugins/io.github.elwoodradley.omafleet/bin/omafleet init <private-git-url>
```

`init` writes this machine's profile, clones (or creates) the fleet repo, and
links `omafleet` into `~/.local/bin`. Leave the URL off to start with a local
repo and add the remote later with `omafleet init <private-git-url>`.

Requirements, all shipped with Omarchy: `python3` (standard library only),
`git`, `gum`, `pacman`, and `yay` for AUR packages.

## Use

On the machine the others should match:

```bash
$EDITOR ~/.local/share/omafleet/repo/fleet.toml   # choose dotfiles, /etc files, services
omafleet baseline                                 # capture, commit, push
```

The first baseline lists this machine's explicitly installed packages so you
can untick the ones that should stay here only. Later baselines ask only about
packages installed since; `omafleet baseline --review-packages` asks again
about all of them.

On every other machine:

```bash
omafleet init <private-git-url>
omafleet import --dry-run     # plan only
omafleet import               # review, tick, apply
```

| Command | What it does |
|---|---|
| `omafleet baseline` | Capture this machine, commit and push to the fleet repo |
| `omafleet import` | Plan, review and apply what is missing. `--dry-run` changes nothing; `--from file.tar.gz` uses an offline bundle |
| `omafleet compare` | Read-only table of every machine against the baseline (`--all` for matching rows too) |
| `omafleet status` | How this machine differs, from the copy already on disk (no network) |
| `omafleet checkin` | Report this machine's state to the fleet without changing it |
| `omafleet doctor` | Setup, plugin dependencies (for example `hey-cli` for the HEY plugins), failed services |
| `omafleet rollback` | Restore the files the last import changed |
| `omafleet export -o file.tar.gz` | Offline bundle for USB, Syncthing or LocalSend |
| `omafleet machines` | Fleet machines and whether they are online (via Tailscale). `--discover` also asks other online Tailscale machines whether they have omafleet |
| `omafleet status <machine>` | That machine's drift, over SSH |
| `omafleet push <machine>` | Run `omafleet import` on that machine over SSH. `--all` for every online machine, one at a time; `--dry-run` to only show its plan |
| `omafleet ssh <machine>` | Open a shell there with your own SSH identity |
| `omafleet baseline --on <machine>` | Make another machine the baseline |
| `omafleet ssh-key` / `omafleet authorize <machine>` | Create this fleet's SSH key, and accept it on a target |

## Remote control over SSH

One machine can drive the others, so you never have to walk to a laptop to
sync it. It is plain SSH (over Tailscale when it is running): no new daemon and
no open port beyond `sshd`.

```bash
omafleet machines                 # who is in the fleet, and who is online
omafleet push xps --dry-run       # xps's plan, nothing changed
omafleet push xps                 # review and apply on xps, from here
omafleet push --all               # every online machine, one at a time
```

`push` runs `ssh -t <host> omafleet import`, so `sudo` prompts and Omarchy's
plugin warning appear in your terminal exactly as if you were sitting at that
machine. Offline machines are skipped and listed.

A machine joins the list after its first `omafleet baseline`, `import` or
`checkin`. Its Tailscale address is matched from that report; if Tailscale is
not in use, omafleet uses the machine's name as the SSH host, or what you set
under `[remotes]` in `machine.toml`.

To use a dedicated key instead of your own SSH identity:

```bash
omafleet ssh-key            # on the machine that drives: creates ~/.ssh/omafleet_ed25519
omafleet authorize desk     # on each target: accepts desk's key after showing its fingerprint
```

`authorize` adds the key to `~/.ssh/authorized_keys` behind a forced command,
so that key can only run `omafleet import`, `baseline`, `status` and `checkin`
on the target; it cannot open a shell, forward ports, or pass other options.
`--unlocked` skips the lock. The key has no passphrase, which is why the lock
is the default. The target needs `sshd` running
(`sudo systemctl enable --now sshd`).

## Bar widget

- A dot on the icon: urgent colour when this machine has drifted, accent
  colour when only another machine has.
- Tabs: **Overview**, **Machines**, **Plugins**, **Packages**, **Dotfiles**,
  **System**, **Browser**, **Fleet** (the compare table). Tab cycles them.
- **Machines** shows a card per machine in that machine's own theme colours:
  model, CPU, GPU, memory, disk, Omarchy version, kernel, theme, uptime,
  battery and its health, Tailscale address, last seen, drift, last sync and
  who pushed it, pending updates and failed units. Buttons: **Pull from
  baseline**, **Dry run**, **SSH in**, **Make this the baseline**; each opens
  a floating terminal.
- Other machines' cards show their last report. By default the widget never
  uses the network, so those reports are as fresh as your last `omafleet`
  command. Turn on "Fetch the fleet repo in the background" in the widget's
  settings to have it pull your fleet repo on each check.

## What a baseline captures

| Section | Contents | How import applies it |
|---|---|---|
| Omarchy | Version, theme, font | Reported; theme and font only if ticked |
| Plugins | Third-party id, git URL, enabled state, bar section. Built-ins: enabled state only | `omarchy plugin add <url>` for missing ones, so Omarchy's own warning is always shown |
| Packages | Explicitly installed repo packages minus Omarchy's defaults, and AUR packages | `sudo pacman -S --needed` / `yay -S --needed` for the missing set |
| Dotfiles | The files and folders listed in `fleet.toml` | Copied if missing; shown as a diff if different |
| System | The `/etc` files listed in `fleet.toml` | Diff, one confirmation per file, then `sudo install` |
| Services | Enabled state of the listed system and user units | `systemctl enable --now` |
| Browser | Firefox `policies.json` and the default profile's `user.js`, LibreWolf `librewolf.overrides.cfg`, named Chromium/Brave managed policy files | As files above; policies need sudo |

Browser sync is settings and extension lists only. Extensions travel as IDs
inside the policy file and are installed by the browser itself. History,
cookies, sessions, saved passwords and profile folders are never read.

## Machine profile

`~/.config/omafleet/machine.toml` stays on the machine:

```toml
name = "xps"
tags = ["laptop", "intel"]
hold_omarchy_version = "4.5"     # items that need a newer Omarchy wait
skip = ["packages.repo:steam", "plugins:davedes.netspeed"]

[remotes]                        # only if Tailscale cannot find a machine
desk = "me@desk.lan"
```

Rules in `fleet.toml` decide which machines an item is for. A machine's name
counts as a tag.

```toml
[rules]
"packages.repo:rocm-smi-lib" = { only = ["amd"] }
"plugins:acme.weather" = { min_omarchy = "4.6", requires = ["curl"] }
```

`~/.config/hypr/monitors.lua` is kept to the machine it describes unless you
give it a rule of its own.

## Safety

- Import only adds by default. Missing items are ticked, different ones are
  not, and nothing is ever removed.
- Every file it overwrites is first copied to
  `~/.local/share/omafleet/backups/<timestamp>/`, with a journal that
  `omafleet rollback` replays. Packages, plugins and services are not undone
  automatically; rollback prints the command for each.
- Secrets never travel: `~/.ssh`, keyrings, tokens, `.env` files, browser
  profiles, and any file that contains a private key or a recognisable access
  token are refused even if listed. JSON under `~/.config/omarchy/` has
  token-like keys removed on capture, and a machine's own values are put back
  on import.
- The fleet repo must be private. Before every push omafleet asks the host,
  without credentials, whether a stranger can read the repo, and refuses if so
  or if it cannot tell.
- A baseline from another machine is validated before use: package names, unit
  names, plugin ids and URLs, and every file path. Entries that fail are
  dropped with a warning.
- The widget makes no network requests unless you turn on background fetch,
  and then only a `git pull` of your fleet repo. Otherwise the network is used
  only by commands you run: git to your fleet repo, and SSH to your machines.
- A machine's report (the facts on its card) goes to your private fleet repo
  and nowhere else.

## Not in this version

- A per-machine logo on the cards; they use the machine's theme colours.

- Removing things that are on a machine but not in the baseline.
- Continuous file sync (use Syncthing), app data, or non-Omarchy distros.
- Plugin widget settings, unless you list `~/.config/omarchy/shell.json` as a
  dotfile.

## Ideas for later

- **Rings.** Tag machines `canary` or `stable`; stable machines get an update
  only after you mark it good on the canary.
- **Fleet commands.** `omafleet run --all '<command>'`, results in one table.
- **Theme party.** One theme across every machine from the bar.
- **Baseline history.** Diff two baselines, or roll a machine back to a date.
- **Bootstrap.** One command on a new install joins the fleet and imports.
- **Health alerts.** Notify on drift, a disk past 90%, falling battery health,
  or a machine unseen for N days.
- **Wake on LAN** for sleeping desktops.
- **Fleet report.** `omafleet report` to Markdown or HTML.
- **Ignore from the diff.** "Never sync this here," saved to `machine.toml`.

## Tests

```bash
tests/test_omafleet.py
node tests/model.test.js
omarchy plugin validate .
```

## Remove

```bash
omarchy plugin remove io.github.elwoodradley.omafleet
rm ~/.local/bin/omafleet
rm -r ~/.config/omafleet ~/.local/share/omafleet   # profile, fleet repo clone, backups
```
