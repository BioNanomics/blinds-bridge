#!/usr/bin/env python3
"""Stand-in for the MNI card and its blinds, on a virtual serial port (macOS, Linux).

    python3 test/fake_mni.py --pty /tmp/blinds-sim/ports/Blinds_sim 1='Window Left' 2='Window Right'

Prints what each blind does. Like the real card it never answers. While it runs, type:

    unplug     the Pico has no power: the port stays, commands are lost
    plug       the Pico is back
    stop       PtyServer stops: the port is gone
    start      PtyServer is back
    blinds     where every blind is now
"""
import argparse
import os
import re
import select
import sys
import tty

COMMAND = re.compile(r'^#255\.(\d+)\.255\.A=(DN|G3|G2|G1|UP)$')
WORDS = {'DN': 'down', 'G3': '25 %', 'G2': '50 %', 'G1': '75 %', 'UP': 'up'}


class FakeMni:
    def __init__(self, link, names):
        self.link = link
        self.names = names                         # '01' -> name
        self.levels = {n: 'DN' for n in names}     # where the blinds really are
        self.commands = []
        self.plugged = True
        self.buf = b''
        self.fd = None
        self.start()

    def start(self):
        if self.fd is None:
            self.fd, self.other_end = os.openpty()
            tty.setraw(self.other_end)
            os.makedirs(os.path.dirname(self.link), exist_ok=True)
            self.unlink()
            os.symlink(os.ttyname(self.other_end), self.link)

    def stop(self):
        if self.fd is not None:
            self.unlink()
            os.close(self.other_end)
            os.close(self.fd)
            self.fd = None

    def unlink(self):
        if os.path.islink(self.link):
            os.unlink(self.link)

    def read(self, timeout=0.05):
        if self.fd is not None and select.select([self.fd], [], [], timeout)[0]:
            *lines, self.buf = (self.buf + os.read(self.fd, 4096)).split(b'\r')
            for line in lines:
                self.command(line.decode('ascii', 'replace'))

    def command(self, line):
        if not self.plugged:
            print('  (the Pico has no power: a command was lost, no blind moves)')
            return
        self.commands.append(line)
        m = COMMAND.match(line)
        if not m or m.group(1) not in self.levels:
            print(f'  (no blind does anything with {line!r})')
            return
        self.levels[m.group(1)] = m.group(2)
        print(f'  {self.names[m.group(1)]} moves: {WORDS[m.group(2)]}')

    def keyboard(self, line):
        word = line.strip()
        if word == 'unplug':
            self.plugged = False
            print('  The Pico is unplugged. Commands are lost from now on, and nobody is told.')
        elif word == 'plug':
            self.plugged = True
            print('  The Pico is plugged in again.')
        elif word == 'stop':
            self.stop()
            print('  The port is gone.')
        elif word == 'start':
            self.start()
            print('  The port is back.')
        elif word == 'blinds':
            for number, name in self.names.items():
                print(f'  {name} is {WORDS[self.levels[number]]}')
        elif word:
            print('  Not understood. Type  unplug, plug, stop, start  or  blinds')


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--pty', required=True, metavar='LINK')
    ap.add_argument('blinds', nargs='+', metavar='NUMBER=NAME')
    args = ap.parse_args()
    names = {f'{int(number):02d}': name for number, _, name in (b.partition('=') for b in args.blinds)}
    card = FakeMni(args.pty, names)
    try:
        while True:
            if select.select([sys.stdin], [], [], 0)[0]:
                line = sys.stdin.readline()
                if not line:
                    break
                card.keyboard(line)
            card.read()
            if card.fd is None:
                select.select([sys.stdin], [], [], 0.05)
            sys.stdout.flush()
    except KeyboardInterrupt:
        pass
    finally:
        card.stop()


if __name__ == '__main__':
    main()
