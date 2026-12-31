# Web UI to control the blinds

**Status: first version built. On 2026-12-31 Up and 50 % worked with real blinds, from a browser on a Mac. Not tried
on a phone yet.** How to set it up and how it behaves is in the [README](../README.md#web-ui), and what was tested in
its [Test status](../README.md#test-status).

## The idea

1. A person at a workplace scans a code there, and the UI opens on their phone.
2. They sign in with the username and password of that workplace.
3. They can then control only the blinds of that workplace.

## Decided

- One login per workplace, not per person.

## Built this way, to be confirmed

- Each blind has a button for each of its five levels: Up, 75 %, 50 %, 25 % and Down.
- The page says what was last sent, because the blinds do not report back.
- It looks and signs in like the [lights part](https://github.com/BioNanomics/lights-bridge).
- It runs on the Pi, inside the bridge for the Home app: only one program can use the blinds port.

## Still open

1. Which blinds belong to which workplace. It is a setting in `config.yaml`.
2. Whether a sign-in is wanted at all. An [earlier proposal](proposal-homebridge-mechonet.md) for the blinds had none: the
   code itself held a key for the room.
3. Lights and blinds are two pages with two logins for now. Where one shared UI runs, and which repository holds it.
4. A stop button. The bridge knows no command for it.
5. The certificate, the address in the code, how long a sign-in lasts, and who chooses the passwords: the same
   questions as for the lights.
