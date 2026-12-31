# blinds-bridge

Control MechoNet blinds from the Apple Home app on an iPhone. This program runs on
a Raspberry Pi and appears in the Home app as **Blinds**, with one tile per blind. It can also
serve a [web page](#web-ui) that controls the blinds of one workplace.

This repository is only the blinds program. Carrying its commands over WiFi to the
blinds controller is the job of `remote-serial-pico-v2`, which you install first.

Read the [known issues](#known-issues) before you rely on it.

```
iPhone ──WiFi──> blinds-bridge ──> serial port ──> remote-serial-pico-v2 ──WiFi──> Pico W ──> MNI card ──> blinds
                 └──────────── on the Raspberry Pi ───────────┘
```

## The repositories

| Repository | What it does |
| --- | --- |
| [remote-serial-pico-v2](https://github.com/BioNanomics/remote-serial-pico-v2) | Connects the Pi to the MNI card over WiFi. **Set it up first** |
| **blinds-bridge** (this one) | Shows the blinds in the Home app |
| [lights-bridge](https://github.com/BioNanomics/lights-bridge) | The same for Wattstopper DLM lights. Optional; it can run on the same Pi |

<details>
<summary>Words used here</summary>

- **Raspberry Pi (the Pi):** the small computer this program runs on.
- **Pico W:** a small WiFi board wired to the MNI card.
- **MNI card:** the MechoNet controller that moves the blinds. A computer controls it over RS-232.
- **Serial port:** where this program sends its commands. `remote-serial-pico-v2`
  makes one on the Pi for each Pico.

</details>

## Before you start

- A Raspberry Pi with [remote-serial-pico-v2 installed](https://github.com/BioNanomics/remote-serial-pico-v2#part-1--set-up-the-raspberry-pi).
- A Pico W [set up from that Pi](https://github.com/BioNanomics/remote-serial-pico-v2#part-2--load-the-software-onto-the-pico) and wired to the
  MNI card through an RS-232 to TTL converter.
  See [Wiring](#wiring).
- The Pico's port [named](https://github.com/BioNanomics/remote-serial-pico-v2#naming-your-serial-ports) `Blinds_pico`. Check that it
  is connected with `remote-serial-pico status`.
- An iPhone on the same WiFi network as the Pi.

Only using blinds that are already set up? Read [Controlling the office blinds from your iPhone](docs/home-app-setup.md) instead.

## Wiring

Between the Pico W and the RS-232 to TTL converter:

| Pico W | Converter |
| --- | --- |
| GP4 (sends) | RXD |
| GP5 (receives) | TXD |
| GND | GND |
| 3.3 V | VCC |

Sending goes to receiving, so the two data wires cross. This was confirmed on the lights Pico
(2026-12-29), not separately on the blinds Pico. The older diagram in
`remote-serial-pico-v2` (`img/2.jpg`) shows TX to TX and RX to RX; do not follow it.
The converter's serial plug goes to the MNI card. Never wire RS-232 straight to the
Pico: its pins are 3.3 V.

## Install

1. On the Pi, download it and run the installer. The first run creates the
   settings file and does not start anything yet:
   ```bash
   git clone https://github.com/BioNanomics/blinds-bridge.git
   cd blinds-bridge
   sudo ./install.sh
   ```
2. Open the settings file:
   ```bash
   sudo nano /opt/blinds-bridge/config.yaml
   ```
   Set the port, and add one line per blind: the name to show, and the blind's number.
   ```yaml
   Port: /opt/remote-serial-pico/ports/Blinds_pico
   Blind.Drew: 20
   ```
   Not sure of the numbers? See [Find the blind numbers](#find-the-blind-numbers).
3. Run the installer again to start it, then check it:
   ```bash
   sudo ./install.sh
   sudo ./install.sh doctor
   ```
   A good result looks like this:
   ```
   OK    HAP-python 6.0.1
   OK    config /opt/blinds-bridge/config.yaml
   OK    port /opt/remote-serial-pico/ports/Blinds_pico
   OK    service running
   OK    pairing file private
   ```
4. [Pair it with the Home app](#pair-it-with-the-home-app).

`Port:` is the only link to `remote-serial-pico-v2`; any serial port wired to the
MNI card works. The other settings are explained in
[config.example.yaml](config.example.yaml). Nothing else may use the port at the
same time, so stop an older Node-RED flow first.

**Update:** `git pull`, then `sudo ./install.sh`. **Remove:** `sudo ./install.sh
uninstall`, which keeps the settings and the pairing.

## Find the blind numbers

Each blind has a number, set when the MechoNet system was installed. The MNI card does not
answer, so the bridge cannot look the numbers up. Use the installer's list or
the old Node-RED flow. To check one, add it to `config.yaml` with any name, move it
in the Home app and see which blind moves. Then correct the name.

## Move from the bridge inside remote-serial-pico-v2

New installations can skip this section.

A Pi that ran the blinds bridge from [`remote-serial-pico-v2` PR #3](https://github.com/BioNanomics/remote-serial-pico-v2/pull/3) can keep its
pairing, rooms and names. Both use the service name `blinds-bridge`, so this
installer takes the old service over.

Save the old service file first, for the way back:

```bash
mkdir -m 700 ~/blinds-backup
sudo cp -p /etc/systemd/system/blinds-bridge.service /opt/remote-serial-pico/data/blinds-bridge.state /opt/remote-serial-pico/data/blinds-positions.json ~/blinds-backup/
sudo ls -l ~/blinds-backup
```

Then move over:

```bash
sudo ./install.sh                                  # creates user, folders and config; the old bridge keeps running
sudo nano /opt/blinds-bridge/config.yaml           # copy the Blind. lines; set Port:
sudo systemctl stop blinds-bridge.service
cd /opt/remote-serial-pico/data
sudo install -o blinds-bridge -g blinds-bridge -m 600 blinds-bridge.state blinds-positions.json /var/lib/blinds-bridge/
cd - && sudo ./install.sh && sudo ./install.sh doctor
```

The first `install.sh` says that the config lists no blinds and that it did not start. That
is expected: the new config is still empty. From `systemctl stop` until the last
`install.sh` the blinds are not in the Home app; on the office Pi that took a few seconds.

`BlindsBoard: X` becomes `Port: /opt/remote-serial-pico/ports/X`, and the
optional settings lose their `Blinds` prefix (`BlindsBridgePort` is now
`HomeKitPort`). Move a blind from the Home app to check. Only then remove the
`Blinds…` and `Blind.` lines from `/opt/remote-serial-pico/config.yaml`, and
install `remote-serial-pico` from a version without the bridge: the PR #3
version removes any service named `blinds-bridge` when `BlindsBoard` is gone,
and takes it back when it is not.

**The way back**, as long as those lines and the old version are still there:

```bash
sudo systemctl stop blinds-bridge.service
sudo cp -p ~/blinds-backup/blinds-bridge.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl start blinds-bridge.service
```

This move was done on the office Pi on 2026-12-31, to `facd073`: all 20 blinds were there, the pairing was kept,
and no blind was sent a command by the move. The way back has not been needed or tried.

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

**No setup code in the log?** The code is printed only when the bridge starts, and
the Pi drops old log lines. While the bridge is not paired yet, restart it and
it prints a new code; the old one stops working:

```bash
sudo systemctl restart blinds-bridge.service
```

A bridge that is already paired prints no code and needs none.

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
use "A" as well. On 2026-12-29 one blind did obey a single "B" close, so this is
not fully understood; see [Blinds moving on their own](#blinds-moving-on-their-own).

The MNI card sends no reply to either form, so the bridge cannot read where a
blind is. It shows each blind at the level it was last sent (kept across
restarts in `blinds-positions.json` next to the pairing file). A blind moved by
a wall switch is not seen.

## Web UI

A page on a phone that controls the blinds of one workplace, without the Home app. Each blind has five
buttons: Up, 75 %, 50 %, 25 % and Down. It is off until you set it up. Up and 50 % work with real blinds from
a browser on a Mac; the rest and a phone have not been tried yet, see [Test status](#test-status). You can [try it with
simulated blinds](#try-the-web-ui) on your own computer.

Each workplace has one username and password, shared by whoever works there, and its own list of blinds.

1. Make a certificate, so that the password is encrypted on the WiFi. Replace `NAME` with the name of the Pi:
   ```bash
   sudo openssl req -x509 -newkey rsa:2048 -nodes -days 825 -subj "/CN=NAME.local" \
     -addext "subjectAltName=DNS:NAME.local" \
     -keyout /opt/blinds-bridge/web.key -out /opt/blinds-bridge/web.crt
   sudo chown root:blinds-bridge /opt/blinds-bridge/web.key
   sudo chmod 640 /opt/blinds-bridge/web.key
   ```
   Phones warn about a certificate made like this, because nobody they know has signed it. One from a
   certificate authority that the phones trust gives no warning.
2. Add to `/opt/blinds-bridge/config.yaml`:
   ```yaml
   WebPort: 8444
   WebCert: /opt/blinds-bridge/web.crt
   WebKey: /opt/blinds-bridge/web.key
   Workplace.desk-1: Drew, Conference East
   ```
   The names are those of the `Blind.` lines, in the order to show them. One line per workplace.
3. Start it, then choose the username and password. Setting them again later replaces them, at
   once, and signs everybody out at that workplace:
   ```bash
   sudo ./install.sh
   sudo ./install.sh login desk-1
   sudo ./install.sh doctor
   ```
4. Make a QR code of the address `https://NAME.local:8444/w/desk-1`, for example with
   `qrencode -o desk-1.png "https://NAME.local:8444/w/desk-1"` (`sudo apt install qrencode` if the Pi does not have
   it), and put it at the workplace. The code holds only the address, no password.

How it behaves:

- **It shows what was last sent, not where the blind is.** The MNI card never answers. A blind moved at the wall is
  not seen, and while the Pico is offline a command is lost without an error (see [Known issues](#known-issues)). The
  page tells people to look at the blind.
- If the port is not there, it says **Not connected**, and a command that could not be written is an error.
- It is part of the bridge, because only one program can use the blinds port. The Home app and the web UI
  take turns, and each shows what the other sent last.
- Every request is checked on the Pi: is it signed in, and is the blind one of that workplace.
- A sign-in lasts 12 hours (`WebSignInHours`), also after the person has left the workplace, as long as the phone can
  still reach the Pi. A restart of the bridge signs everybody out.
- After 5 wrong tries from one device, or 30 at one workplace, signing in is refused until 15 minutes after the
  first of them. That includes the right password. Whoever is signed in already is not affected.
- If it cannot start, for example because of the certificate, the Home app bridge runs without it and the log says why.

### Try the web UI

This needs no Pi, no blinds and no iPhone. One command sets it up, asks you to choose a login, starts simulated
blinds and the bridge, and opens the page:

```bash
bash test/try-web-ui.sh
```

It shows what each simulated blind does, and tells you what to type to unplug the Pico. Control-C stops everything.
It starts with three made-up blinds. To try others, list them in `.try-web-ui/blinds.txt`, one `Name: number` per line,
and start it again.

## Troubleshooting

| What you see | What it means |
|---|---|
| **Blinds** does not appear under More options | The iPhone is not on the Pi's network, or the bridge is not running: `systemctl status blinds-bridge.service`. Networks that block multicast (mDNS) between devices hide it too |
| A blind shows **No Response** after a move | The bridge could not open the port: `remote-serial-pico-v2` is not running, or the Pico has not connected since it started. `remote-serial-pico status`, then `sudo journalctl -u blinds-bridge.service -n 30` |
| The Home app shows a blind moved, the blind did not | The Pico may be offline, see [known issues](#known-issues). Otherwise the command went out but the card ignored it: check the blind number, and that nothing sent it "B" commands. `grep "command to" /opt/remote-serial-pico/data/ptyserver.log` shows every command |
| Every blind shows closed after installing | Expected: the bridge has not sent them anything yet |
| No setup code in the log | See [Pair it with the Home app](#pair-it-with-the-home-app) |
| Need to pair again (lost the Home, new phone owner) | Remove **Blinds** from the Home app, then on the Pi: `sudo systemctl stop blinds-bridge.service`, delete `blinds-bridge.state` in `/var/lib/blinds-bridge`, start it again and pair with the new setup code from the journal |

## Known issues

- **Open: a move is shown as done while the Pico is offline.** The port stays open when the
  Pico loses its connection, and commands written to it are lost. The Home app then
  shows the blind as moved although it did not. `lights-bridge` had the same bug and
  solves it by waiting for the controller's answer, but the MNI card does not
  answer, so this bridge needs another way to notice. Until then, check with
  `remote-serial-pico status`. After a power loss, `remote-serial-pico status` can still say "connected" for a while: on 2026-12-29 it took more than 15 minutes.
- **Open: a blind can move on its own**, see below.

## Blinds moving on their own

Mecho support told Raj (2024) that blinds driven by "A" commands roll up every
hour unless the commands are repeated.

**Seen on 2026-12-29:** Drew (20) opened by itself about an hour after a close.

**The idea being tested:** about 65 minutes after an "A" command, a blind goes back to the
level of its last "B" command. If so, one "B" close would make "closed" the level it
goes back to.

**The test, the same day:**

| Time | Sent to Drew |
| --- | --- |
| 17:09:30 | `#255.20.255.B=DN`, one "B" close, sent directly and not by this bridge. Drew closed |
| 17:10:37 to 17:10:56 | "A" commands from the Home app: to half open, then closed (`A=DN`) |
| after that | nothing |

**Result so far:** Drew was still closed at 18:43, about 90 minutes after the last "A"
command. That fits the idea, but it is one test with one blind, so it is not proven. Still
to do: repeat it, over a longer time and with other blinds.

The bridge itself still sends only "A" commands. If blinds move on their own, `RefreshMinutes: 50`
makes it resend every blind's last level every 50 minutes (restart the bridge after
setting it). It is off by default, and has not been tested on the real blinds.

## Check it on the real blinds

After an install or an update:

1. `sudo ./install.sh doctor` shows only `OK`.
2. The tiles show the right names.
3. Move each blind in the Home app: open, closed and half open. The real blind follows.
4. `sudo systemctl restart blinds-bridge.service`. The tiles come back with the same
   positions, without pairing again.
5. Close a blind, leave it alone, and look again after two hours. It should still be closed.

## Test status

**Home app: tested and working** on an iPhone, with a simulated MNI card:
pairing, opening and closing, and the slider moving to the nearest of the five
positions.

**Real blinds**, on 2026-12-31, with `facd073` on the office Pi:

| Tested | Result |
| --- | --- |
| Move from the bridge inside `remote-serial-pico-v2` | All 20 blinds set up, pairing kept, no command sent to a blind |
| Web page in a browser on a Mac: Up on two blinds, and 50 % | **Works** |
| Home app on an iPhone after the move | Works without pairing again. The log has 50 % and then Down, a second apart, for the same two blinds. Where the blinds stopped was not noted |

**Still open on the real blinds:**

- 75 % and 25 %, Down from the web page, and the other 18 blinds: the log has no such command.
- Whether the Home app and the web page show the same after a change in one of them.
- The web page on a phone: the only sign-in in the log of 2026-12-31 came from the Mac.
- A restart of the service, and `RefreshMinutes`.

## Security

- The pairing file (`/var/lib/blinds-bridge/blinds-bridge.state`) holds the bridge's
  private key. It is written 0600; `doctor` checks.
- The service runs as its own user, `blinds-bridge`, with a read-only file system
  except `/var/lib/blinds-bridge`. It joins the group that owns the serial port.
- It listens on TCP 51826 for the Home app; HomeKit encrypts and authenticates
  that traffic itself.
- The web UI, if it is set up, listens on `WebPort`: encrypted with HTTPS, or without a certificate only on the
  computer itself. Passwords are kept only as salted scrypt hashes, in `/var/lib/blinds-bridge/web-logins.json`
  (0600; `doctor` checks). Anyone who has a workplace's password can use it from anywhere on the network.

## Development

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m unittest discover -s test
bash test/install/run.sh      # the installer, in a container; needs Docker
```

## Background

This code started in [remote-serial-pico-v2 PR #3](https://github.com/BioNanomics/remote-serial-pico-v2/pull/3) and has its
earlier history there. It replaces the blinds part of
[node-red-bridge](https://github.com/BioNanomics/node-red-bridge), Raj's Node-RED
flow, whose repository also has the [MechoNet manual](https://github.com/BioNanomics/node-red-bridge/blob/main/docs/Mecho_Shade_Serial_Protocol.pdf).
