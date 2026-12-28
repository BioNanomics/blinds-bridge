# blinds-bridge

Shows MechoNet blinds in the Apple Home app, with no Node-RED in between. It
appears there as a bridge named **Blinds** with one window covering per blind,
and talks to the blinds controller (MNI card) through a serial port:

```
iPhone Home app ──WiFi──> blinds-bridge (Pi) ──> serial port ──> MNI card ──> blinds
```

The serial port is normally a virtual one from `remote-serial-pico-v2`, which
carries it over WiFi to a Pico wired to the MNI card.

## Install

On the Pi, with [remote-serial-pico-v2](https://github.com/BioNanomics/remote-serial-pico-v2) already running:

```bash
git clone https://github.com/BioNanomics/blinds-bridge.git
cd blinds-bridge
sudo ./install.sh                                  # first run: creates the config
sudo nano /opt/blinds-bridge/config.yaml
sudo ./install.sh                                  # starts the service
sudo ./install.sh doctor                           # checks it
```

`Port:` in the config is the only link to `remote-serial-pico-v2`: any serial
port wired to the MNI card works. All settings are explained in
[config.example.yaml](config.example.yaml). To update, `git pull` and run
`sudo ./install.sh` again. `sudo ./install.sh uninstall` removes the service and
keeps the config and the pairing.

## Move from the bridge inside remote-serial-pico-v2

A Pi that ran the blinds bridge from `remote-serial-pico-v2` PR #3 can keep its
pairing, rooms and names. Both use the service name `blinds-bridge`, so this
installer takes the old service over.

```bash
sudo ./install.sh                                  # creates user, folders and config
sudo nano /opt/blinds-bridge/config.yaml           # copy the Blind. lines; set Port:
sudo systemctl stop blinds-bridge.service
cd /opt/remote-serial-pico/data
sudo install -o blinds-bridge -g blinds-bridge -m 600 blinds-bridge.state blinds-positions.json /var/lib/blinds-bridge/
cd - && sudo ./install.sh && sudo ./install.sh doctor
```

`BlindsBoard: X` becomes `Port: /opt/remote-serial-pico/ports/X`, and the
optional settings lose their `Blinds` prefix (`BlindsBridgePort` is now
`HomeKitPort`). Move a blind from the Home app to check. Only then remove the
`Blinds…` and `Blind.` lines from `/opt/remote-serial-pico/config.yaml`, and
install `remote-serial-pico` from a version without the bridge: the PR #3
version removes any service named `blinds-bridge` when `BlindsBoard` is gone,
and takes it back when it is not.

## Pair it with the Home app

Pair it straight after installing. Until it is paired, anyone on the network who
has the setup code can add it.

1. Find the setup code:
   ```bash
   sudo journalctl -u blinds-bridge.service | grep "setup code"
   ```
2. On an iPhone on the same WiFi: **Home** → **+** → **Add Accessory** →
   **More options…** → **Blinds** → **Add Anyway** (it is not an Apple-certified
   accessory) → enter the setup code.
3. The person pairing must be allowed to add accessories to that Home (its owner
   or an admin).

Once paired, the bridge accepts no new pairing; everyone in the Home sees the
blinds through it. For the people who use the blinds (inviting them, finding
and moving a blind, automations), see [docs/home-app-setup.md](docs/home-app-setup.md). To keep the Home screen tidy, put the blinds in one room
(Home Settings → Rooms), or group them (a blind's settings → **Group with Other
Accessories**). A group tile moves every blind in it at once.

## Add, rename or remove a blind

Edit the `Blind.` lines and restart the bridge:

```bash
sudo systemctl restart blinds-bridge.service
```

The Home app knows each blind by its **number**, so reordering lines or changing
a name keeps its room and settings; changing a number makes it a new blind.
No new pairing is needed.

A name changed here reaches only blinds the Home app has not seen yet: once a
blind has been added, the Home app keeps its own name for it. Rename it there
too (long-press the blind → settings → its name).

## What the bridge sends

```
#255.<blind>.255.A=<level>\r      level: DN, G3, G2, G1, UP
```

A Home app position goes to the nearest level (0 % DN, 25 % G3, 50 % G2,
75 % G1, 100 % UP), the same mapping Raj's Node-RED flow used.

Only **"A"** commands: on the bench (2026-12-17) a blind that had been sent an
"A" command ignored "B" commands afterwards, so mixing the two leaves blinds
that do not respond. Anything else that sends commands to these blinds should
use "A" as well.

The MNI card sends no reply to either form, so the bridge cannot read where a
blind is. It shows each blind at the level it was last sent (kept across
restarts in `blinds-positions.json` next to the pairing file). A blind moved by
a wall switch is not seen.

## Troubleshooting

| What you see | What it means |
|---|---|
| **Blinds** does not appear under More options | The iPhone is not on the Pi's network, or the bridge is not running: `systemctl status blinds-bridge.service`. Networks that block multicast (mDNS) between devices hide it too |
| A blind shows **No Response** after a move | The bridge could not open the board's port: the Pico is not connected. `remote-serial-pico status`, then `sudo journalctl -u blinds-bridge.service -n 30` |
| The Home app shows a blind moved, the blind did not | The command went out but the card ignored it: check the blind number, and that nothing sent it "B" commands. `grep "command to" /opt/remote-serial-pico/data/ptyserver.log` shows every command |
| Every blind shows closed after installing | Expected: the bridge has not sent them anything yet |
| Need to pair again (lost the Home, new phone owner) | Remove **Blinds** from the Home app, then on the Pi: `sudo systemctl stop blinds-bridge.service`, delete `blinds-bridge.state` in `/var/lib/blinds-bridge`, start it again and pair with the new setup code from the journal |

## Blinds rolling up on their own

Mecho support told Raj (2024) that blinds driven by "A" commands roll up every
hour unless the commands are repeated. If that happens, set
`RefreshMinutes: 50` and restart the bridge: it then resends every blind's
last level every 50 minutes. It is off by default because the bench has not
shown the roll-up.

## Security

- The pairing file (`/var/lib/blinds-bridge/blinds-bridge.state`) holds the bridge's
  private key. It is written 0600; `doctor` checks.
- The service runs as its own user, `blinds-bridge`, with a read-only file system
  except `/var/lib/blinds-bridge`. It joins the group that owns the serial port.
- It listens on TCP 51826 for the Home app; HomeKit encrypts and authenticates
  that traffic itself.

## Development

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m unittest discover -s test
bash test/install/run.sh      # the installer, in a container; needs Docker
```

This code started in `remote-serial-pico-v2` (PR #3) and has its history there.
