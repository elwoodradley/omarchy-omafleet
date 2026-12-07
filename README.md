# omafleet

Move your whole Omarchy setup to a new computer in minutes. Your apps, plugins,
theme, bar, keybindings, touchpad settings and config, captured from the
machine you already like and applied to the new one, instead of installing and
tweaking everything again by hand.

```
new laptop:     install Omarchy, sign in to Tailscale
your computer:  click "Set up a new machine"     (or: omafleet send)
```

The new machine gets the plugin, your setup is copied to it over your own
Tailscale network, and the import runs in a terminal on your computer so you
see what is happening and answer its few questions there.

> **Pre-release.** This is being tested on real machines and is not in the
> Omarchy plugin marketplace yet.

It is a bar widget plus an `omafleet` command. The widget only looks; every
change happens in a terminal where you see the plan and any `sudo` prompt
first. Afterwards it keeps your machines in step: change something on your main
computer, and the others can pull it.

## What moves

- **Apps:** the packages you installed yourself, from the repos and the AUR.
  Drivers, kernels, firmware, microcode, the bootloader and everything Omarchy
  installs itself never move: each machine already has what its own hardware
  needs.
- **Plugins**, by git URL.
- **Bar layout:** the same widgets in the same places, and the same plugins
  switched on. Each machine keeps its own tokens.
- **Theme and font.** A custom theme travels too: by its git URL, or as files
  when it only exists on your computer.
- **The usual config:** `.bashrc`, starship, terminal configs, Hyprland
  keybindings, look-and-feel and input (touchpad, gestures, keyboard), btop
  and lazygit. Monitor layout stays on the machine it describes.

What never moves: `~/.ssh`, keyrings, tokens, `.env` files, browser profiles,
history, cookies or saved passwords.

## Install

On the computer whose setup you want to keep:

```bash
omarchy plugin add https://github.com/elwoodradley/omarchy-omafleet.git --enable
~/.config/omarchy/plugins/io.github.elwoodradley.omafleet/bin/omafleet init
omafleet baseline
```

`init` writes this machine's profile and links `omafleet` into `~/.local/bin`.
`baseline` captures the setup; it asks nothing. Run it again whenever you want
to update what a new machine will get.

Requirements, all shipped with Omarchy: `python3` (standard library only),
`git`, `gum`, `pacman`, and `yay` for AUR packages.

## Set up a new machine

1. On the new machine, install Omarchy, then Tailscale, and let your other
   devices log in to it:
   ```bash
   omarchy install service tailscale
   sudo tailscale set --ssh
   ```
2. On your computer, click the omafleet icon and **Set up a new machine**, or
   run:
   ```bash
   omafleet send
   ```

It finds the new machine in your tailnet, tells you what it is about to do, and
after one confirmation runs four steps in that terminal:

1. **Getting your setup ready:** captures this machine as it is right now.
2. **Connecting:** installs the omafleet plugin on the new machine.
3. **Sending your setup:** if your setup lives in a private GitHub repo and
   `gh` is signed in here, the new machine gets its own key that can reach
   that one repo and nothing else, so it can pull later changes. Otherwise
   the setup is copied straight across.
4. **Installing:** apps, plugins, bar, theme, font and config. Config files
   the new machine already has are replaced with yours, with a backup of each.

What you are asked along the way: the new machine's password for `sudo`, and
Omarchy's own warning for each third-party plugin. If something fails or you
stop it, run `omafleet send` again; it only does what is still missing.

`omafleet send` only talks to a device that is online in your own tailnet, logs
in as you (Tailscale SSH or your usual SSH access; `--user` if the login name
differs), and never uses or copies your own SSH keys. `omafleet rollback` on
the new machine restores the files it replaced. `--no-link` skips the repo key.

### Without Tailscale

Carry the setup on a USB stick instead:

```bash
omafleet export -o setup.tar.gz          # on your computer
omafleet import --from setup.tar.gz      # on the new machine, after installing the plugin
```

## Keeping several machines in step

Optional. Give the setup a private git repo and every machine can pull changes
and report how it differs:

```bash
omafleet init <private-git-url>     # on each machine
omafleet baseline                   # on the one the others should match
omafleet import                     # on the others
```

omafleet refuses to push to a repo it can see is public. The widget's
**Machines** tab then shows a card per machine, and **Differences** shows what
does not match.

### Advanced

Everything else is opt-in through `~/.local/share/omafleet/repo/fleet.toml` on
the baseline machine: extra dotfiles, `/etc` files, services, browser policies,
per-machine tags and rules, and `include_hardware`. `omafleet baseline
--review-packages` lets you tick packages one by one, and `omafleet import
--choose` does the same for every item on import.

| Command | What it does |
|---|---|
| `omafleet baseline` | Capture this machine, commit and push to the fleet repo |
| `omafleet send [host]` | Set up a new machine in your tailnet from this one |
| `omafleet import` | Summarise and apply what is missing. `--dry-run` changes nothing; `--choose` ticks item by item; `--from file.tar.gz` uses an offline bundle |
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

A dot on the icon means this machine differs from the baseline (urgent color)
or that another machine does (accent color). Click for the panel:

- **Machines:** one spec sheet per machine, drawn in that machine's own theme
  colors with the Omarchy mark: host, CPU, GPU, display, memory, disk, battery,
  Omarchy version, kernel, packages, theme, uptime and Tailscale address, plus
  where it stands against the baseline. Buttons: Pull baseline, Dry run, SSH
  in, Make baseline.
- **Differences:** only the items that do not match everywhere, one column per
  machine.

Tab switches between them, `r` refreshes, `i` starts an import. Every button
opens a terminal, so you see the plan, each diff and any sudo prompt before
something changes. The mark is read from `/usr/share/omarchy/icon.txt`; the
plugin does not ship a copy.

## What a baseline captures

| Section | Contents | How import applies it |
|---|---|---|
| Omarchy | Version, theme (and a custom theme's files), font | Version is reported; theme and font are set |
| Plugins | Third-party id, git URL, enabled state, bar section. Built-ins: enabled state only | `omarchy plugin add <url>` for missing ones, so Omarchy's own warning is always shown |
| Packages | Explicitly installed repo and AUR packages, minus Omarchy's own and hardware packages | `sudo pacman -S --needed` / `yay -S --needed` for the missing set |
| Dotfiles | The usual config, plus anything listed in `fleet.toml` | Copied if missing; one question if different |
| System (opt-in) | The `/etc` files listed in `fleet.toml` | Diff, one confirmation per file, then `sudo install` |
| Services (opt-in) | Enabled state of the listed system and user units | `systemctl enable --now` |
| Browser (opt-in) | Firefox `policies.json` and the default profile's `user.js`, LibreWolf `librewolf.overrides.cfg`, named Chromium/Brave managed policy files | As files above; policies need sudo |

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

- Import only adds by default, and nothing is ever removed. Anything that
  would overwrite a file is asked about first.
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

## Update

```bash
omarchy plugin update io.github.elwoodradley.omafleet --yes
omarchy restart shell
```

The shell keeps a plugin's panel code in memory until it restarts, so without
the second command the panel can show a mix of old and new.

## Remove

```bash
omarchy plugin remove io.github.elwoodradley.omafleet
rm ~/.local/bin/omafleet
rm -r ~/.config/omafleet ~/.local/share/omafleet   # profile, fleet repo clone, backups
```
