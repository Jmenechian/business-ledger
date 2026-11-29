# Linux viewer laptop deployment

Unattended read-only viewer for a single-user Linux Mint 22 (Ubuntu 24.04
base) laptop. On power-on the laptop logs in automatically, updates the viewer
code, downloads the latest published snapshot and serves the viewer at
`http://127.0.0.1:8080`. The desktop shortcut **Cuentas** opens it in Firefox.
Maintenance happens over SSH from another computer on the LAN.

## Layout

| Path | Contents |
| --- | --- |
| `/opt/business-ledger/bin/` | Boot scripts (`actualizar.sh`, `descargar-datos.sh`, `abrir-cuentas.sh`, `autorizar-drive.sh`) |
| `/opt/business-ledger/versions/<tag>/` | Extracted releases; `.venv` links to a shared environment |
| `/opt/business-ledger/venvs/<hash>/` | Python environments, one per `requirements.txt` content |
| `/opt/business-ledger/current`, `previous` | Symlinks to the active and rollback versions |
| `~/.local/share/business-ledger/config/` | Drive configuration and authorization (mode 700) |
| `~/.local/share/business-ledger/snapshot/` | Last verified `snapshot.db` and `snapshot.json` (mode 700) |
| `~/.config/systemd/user/business-ledger-*` | User units |

`/opt/business-ledger` is owned by the laptop user, so updates never need root.
No credentials, tokens or data live in the repository or the release package.

## Boot flow

All services are **systemd user units** of the laptop user, with
`loginctl enable-linger` so the user manager starts at boot, before the
desktop session, and stays reachable over SSH. This avoids a root service
writing into a home directory, needs no sudo at runtime, and does not depend
on the graphical session starting correctly.

1. `business-ledger-update.service` (oneshot): waits up to ~15 s for DNS,
   asks the GitHub API for the latest release (15 s limit) and installs it if
   new. Without network it exits immediately and the installed version runs.
2. `business-ledger-snapshot.service` (oneshot): runs
   `python -m backend.drive descargar`. On failure the previous copy stays.
   If the snapshot changed while the viewer is running, the viewer restarts.
3. `business-ledger-viewer.service`: `python -m backend.viewer` on
   `127.0.0.1:8080`, `Restart=on-failure`.
4. `business-ledger-snapshot.timer`: repeats step 2 every 30 minutes.

Units 1 and 2 are only ordered before the viewer (`After=`, no `Requires=`),
so a failed update or download never prevents the viewer from starting. With
no network, boot is delayed by about 20 s at most.

The **Cuentas** shortcut waits for the viewer (showing a "Preparando las
cuentas" progress window while an update is still installing) and then runs
`firefox --new-window http://127.0.0.1:8080/`.

On HDD hardware, the first boot after a release whose `requirements.txt`
changed downloads and installs Python wheels and may take several minutes.
Releases that keep the same requirements reuse the existing environment.

## Releases

`.github/workflows/release.yml` runs on a pushed `v*` tag. It builds the
frontend with Node 22, checks a wheel-only install on Python 3.12, and
publishes `business-ledger-<tag>.tar.gz` (backend without tests,
`frontend/dist`, `deploy/linux`, `VERSION`) plus
`business-ledger-<tag>.tar.gz.sha256`. The laptop never needs Node.

```sh
git tag v0.1.0
git push origin v0.1.0
```

The updater uses the unauthenticated GitHub API, so **the repository must be
public** (or the release assets otherwise reachable without a token). The
SHA-256 file detects corrupted or truncated downloads; it comes from the same
release, so it is not a signature.

## Installation

Install Linux Mint with a single user account that has sudo rights. Connect
Wi-Fi with **"All users may connect to this network"** enabled so it comes up
before login.

At the laptop, enable SSH once:

```sh
sudo apt install -y openssh-server
hostname -I
```

From the Windows PC (PowerShell includes `ssh`):

```sh
ssh user@laptop-ip
sudo apt install -y git
git clone https://github.com/Jmenechian/business-ledger.git ~/business-ledger-src
bash ~/business-ledger-src/deploy/linux/instalar.sh            # add --abrir-al-iniciar to open Cuentas at login
```

The installer is idempotent. It installs packages (`python3-venv`, `git`,
`curl`, `openssh-server`, `zenity`, `libnotify-bin`), creates the directories,
installs and enables the units, enables linger, creates the launcher in the
menu and on the desktop, and installs the latest release. Afterwards,
`~/business-ledger-src` can be deleted; to reinstall units later, run
`bash /opt/business-ledger/current/deploy/linux/instalar.sh`.

### Drive authorization

Place the Drive configuration described by the `backend.drive` module at
`~/.local/share/business-ledger/config/drive.json`, then run once:

```sh
/opt/business-ledger/bin/autorizar-drive.sh
```

It runs `python -m backend.drive autorizar --config ~/.local/share/business-ledger/config/drive.json`,
stores the authorization under the same private directory, downloads the
snapshot and restarts the viewer. If the authorization flow uses a local
browser redirect, run it from the laptop desktop or forward the port with
`ssh -L`. Re-run it if access is revoked.

### Automatic login (LightDM)

Use *Login Window → Users → Automatic login*, or:

```sh
sudo install -d /etc/lightdm/lightdm.conf.d
printf '[Seat:*]\nautologin-user=%s\nautologin-user-timeout=0\n' "$USER" |
  sudo tee /etc/lightdm/lightdm.conf.d/70-business-ledger-autologin.conf
```

With automatic login the keyring is not unlocked; Firefox does not need it.
Consider disabling screen lock on resume in *Power Manager* and *Screensaver*.

### GRUB: Linux first, Windows second

Edit `/etc/default/grub` (check `/etc/default/grub.d/` for overrides):

```sh
GRUB_DEFAULT=0
GRUB_TIMEOUT_STYLE=menu
GRUB_TIMEOUT=5
GRUB_DISABLE_OS_PROBER=false
```

Then `sudo update-grub` and confirm a "Windows 7" entry appears in the output.

### Desktop shortcut trust

Xfce asks once before running a desktop launcher that is not marked trusted.
The installer marks it when it can reach the session; if it ran over SSH
before the first desktop login, double-click **Cuentas** once and choose
*Mark as trusted / Marcar como confiable*, or rerun the installer after the
user has logged in.

## Operation

```sh
systemctl --user status business-ledger-viewer
systemctl --user list-timers business-ledger-snapshot.timer
journalctl --user -u business-ledger-update -u business-ledger-snapshot -u business-ledger-viewer -b
```

Refresh the data now:

```sh
systemctl --user start business-ledger-snapshot.service
```

### Manual update and rollback

```sh
/opt/business-ledger/bin/actualizar.sh            # install the latest release now
/opt/business-ledger/bin/actualizar.sh --estado   # show current, previous and pinned versions
/opt/business-ledger/bin/actualizar.sh --revertir # switch back to the previous version and pin it
/opt/business-ledger/bin/actualizar.sh --liberar  # unpin; the next run updates again
/opt/business-ledger/bin/actualizar.sh --forzar   # unpin and retry releases that failed verification
```

A manual run restarts the viewer when it switches versions. The update unit
stays active after its boot run, so use `systemctl --user restart
business-ledger-update.service` to rerun it through systemd. Only the current
and previous versions and their environments are kept.

## Troubleshooting

| Symptom | Check |
| --- | --- |
| "No se pudieron abrir las cuentas" | `systemctl --user status business-ledger-viewer`; `journalctl --user -u business-ledger-viewer -b` |
| Old data | `journalctl --user -u business-ledger-snapshot -b`; confirm Internet and rerun `autorizar-drive.sh` if Drive reports an authorization error |
| Units do not start at boot | `loginctl show-user "$USER" -p Linger` must say `yes` |
| A release is skipped | It failed checksum or import verification earlier: `ls /opt/business-ledger/versions/.fallida-*`, then `actualizar.sh --forzar` |
| Update never finishes | `journalctl --user -u business-ledger-update -b`; pip output is in the log |
| SSH refused | At the laptop: `sudo systemctl enable --now ssh`; if `ufw` is enabled, `sudo ufw allow ssh` |
| `systemctl --user` fails over SSH | Log in as the laptop user itself (not `su`), so `XDG_RUNTIME_DIR` is set |
