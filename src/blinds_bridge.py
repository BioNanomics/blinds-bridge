"""HomeKit bridge for MechoNet blinds, so the Apple Home app drives them
without Node-RED.

One process on the Pi presents itself to the Home app as a bridge with one
window covering per blind. When someone moves a blind in the Home app, the
bridge writes a MechoNet command into a serial port. With remote-serial-pico-v2
that is the virtual port of the blinds Pico, which carries it to the blinds
controller (MNI card).

Commands are the "A" form Raj's Node-RED flow always sent:

    #255.<blind>.255.A=<level>\r      level: DN, G3, G2, G1, UP

On the bench (2026-12-17) a blind that had been sent an "A" command ignored
"B" commands afterwards, so the bridge sends only "A" commands. The MNI card
sent no reply to either form, so the bridge cannot read a blind's position:
like the Node-RED flow, it reports a blind at the level it was last sent,
once the blind has had time to get there.

Configuration lives in config.yaml (flat `key: value`, read by bridge_config):

    Port: /opt/remote-serial-pico/ports/Blinds_pico   # the serial port
    Blind.Drew: '20'                    # one line per blind: Home app name: number
    HomeKitPort: 51826                  # optional
    StateFile: /var/lib/blinds-bridge/blinds-bridge.state   # optional
    TravelSeconds: 20                   # optional, time a blind takes to move
    RefreshMinutes: 0                   # optional, resend each blind's level
    WebPort: 8444                       # optional: the web UI, see web_ui.py

Run:  python blinds_bridge.py --config config.yaml
The first start prints the setup code to type into the Home app.
"""
import argparse
import json
import logging
import os
import signal
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bridge_config  # noqa: E402
import web_ui  # noqa: E402

log = logging.getLogger('blinds_bridge')

# Home app position (0 = closed/down, 100 = open/up) of each MechoNet level,
# as in the Node-RED flow's mapPercent.
LEVELS = (('DN', 0), ('G3', 25), ('G2', 50), ('G1', 75), ('UP', 100))
LEVEL_POSITION = dict(LEVELS)

# HomeKit PositionState values.
CLOSING, OPENING, STOPPED = 0, 1, 2

# Gap between two commands on the serial line, so a scene that moves every
# blind at once does not run them together on the MNI card.
COMMAND_GAP_S = 0.3

# Dragging a blind's slider in the Home app can send the same position several
# times in a row; the same level to the same blind within this window is sent once.
REPEAT_WINDOW_S = 5.0

# HomeKit accessory id of blind N is AID_BASE + N (ids 1 and 7 are reserved).
AID_BASE = 100

DEFAULT_STATE_FILE = '/var/lib/blinds-bridge/blinds-bridge.state'


def nearest_level(position):
    """The MechoNet level closest to a Home app position (0-100)."""
    position = max(0, min(100, int(position)))
    return min(LEVELS, key=lambda lv: (abs(lv[1] - position), -lv[1]))[0]


def blind_number(value):
    """Normalize a blind number to the two digits the MNI card is sent."""
    text = str(value).strip()
    if not text.isdigit() or not 1 <= int(text) <= 254:
        raise ValueError(f'blind number must be 1-254, got {value!r}')
    return f'{int(text):02d}'


def command(number, level):
    """The MechoNet command that moves one blind to a level."""
    if level not in LEVEL_POSITION:
        raise ValueError(f'unknown level {level!r}')
    return f'#255.{blind_number(number)}.255.A={level}\r'.encode('ascii')


def whole_number(cfg, key, default, low, high):
    value = cfg.get(key, default)
    if isinstance(value, bool) or not str(value).isdigit() or not low <= int(value) <= high:
        raise ValueError(f'{key}: must be a whole number from {low} to {high}, got {value!r}')
    return int(value)


def bridge_settings(cfg):
    """Pull the bridge's settings out of a parsed config.yaml.

    Raises ValueError with a message meant for the person editing the file.
    """
    port = cfg.get('Port')
    if not port:
        raise ValueError('config.yaml has no Port: (the serial port the blinds hang off)')
    blinds = []
    seen = set()
    for key, value in cfg.items():
        if not key.startswith('Blind.'):
            continue
        name = key[len('Blind.'):].strip()
        if not name:
            raise ValueError(f'{key}: needs a name after "Blind."')
        number = blind_number(value)
        if number in seen:
            raise ValueError(f'{key}: blind {number} is listed twice')
        seen.add(number)
        blinds.append((name, number))
    if not blinds:
        raise ValueError("config.yaml lists no blinds: add lines like  Blind.Drew: '20'")
    state_file = str(cfg.get('StateFile') or DEFAULT_STATE_FILE)
    return {
        'port': str(port),
        'blinds': blinds,
        'hap_port': int(cfg.get('HomeKitPort', 51826)),
        'state_file': state_file,
        'positions_file': os.path.join(os.path.dirname(state_file), 'blinds-positions.json'),
        'travel_s': max(0, int(cfg.get('TravelSeconds', 20))),
        'refresh_min': max(0, int(cfg.get('RefreshMinutes', 0))),
        'web': web_settings(cfg, blinds, os.path.dirname(state_file)),
    }


def web_settings(cfg, blinds, state_dir):
    """The settings of the web UI, or None without WebPort."""
    workplaces = {}
    by_name = dict(blinds)
    for key, value in cfg.items():
        if not key.startswith('Workplace.'):
            continue
        workplace = key[len('Workplace.'):].strip()
        if not web_ui.WORKPLACE.fullmatch(workplace):
            raise ValueError(f'{key}: a workplace name has only a-z, 0-9 and "-", 40 at most')
        names = [name.strip() for name in str(value).split(',')]
        for name in names:
            if name not in by_name:
                raise ValueError(f'{key}: there is no blind {name!r}; the blinds are {", ".join(by_name)}')
        if len(set(names)) < len(names):
            raise ValueError(f'{key}: a blind is listed twice')
        workplaces[workplace] = [(name, by_name[name]) for name in names]
    if 'WebPort' not in cfg:
        return None
    port = whole_number(cfg, 'WebPort', None, 1024, 65535)
    if port == whole_number(cfg, 'HomeKitPort', 51826, 1, 65535):
        raise ValueError('WebPort: is the same as HomeKitPort')
    if not workplaces:
        raise ValueError('WebPort: needs a workplace: add a line like  Workplace.desk-1: Drew')
    cert, key = cfg.get('WebCert'), cfg.get('WebKey')
    if bool(cert) != bool(key):
        raise ValueError('WebCert and WebKey: set both, or neither')
    return {
        'port': port,
        'cert': str(cert) if cert else None,
        'key': str(key) if key else None,
        'hours': whole_number(cfg, 'WebSignInHours', 12, 1, 720),
        'workplaces': workplaces,
        'logins_file': os.path.join(state_dir, 'web-logins.json'),
    }


class SerialLine:
    """Writes commands into the board's port, one at a time.

    The port is opened for each command: the symlink follows the board to a new
    pty whenever PtyServer restarts, and nothing here reads from it.
    """

    def __init__(self, path, gap_s=COMMAND_GAP_S, opener=None):
        self.path = path
        self.gap_s = gap_s
        self.lock = threading.Lock()
        self.last = 0.0
        self.opener = opener or (lambda p: os.open(p, os.O_WRONLY | os.O_NOCTTY | os.O_NONBLOCK))

    def send(self, data):
        with self.lock:
            wait = self.last + self.gap_s - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            fd = self.opener(self.path)   # OSError when the board is not connected
            try:
                os.write(fd, data)
            finally:
                os.close(fd)
            self.last = time.monotonic()


class Positions:
    """The level each blind was last sent, kept across restarts."""

    def __init__(self, path):
        self.path = path
        self.lock = threading.Lock()
        try:
            with open(path) as f:
                self.levels = {k: v for k, v in json.load(f).items() if v in LEVEL_POSITION}
        except (OSError, ValueError):
            self.levels = {}

    def get(self, number, default='DN'):
        return self.levels.get(number, default)

    def set(self, number, level):
        with self.lock:
            self.levels[number] = level
            tmp = self.path + '.tmp'
            try:
                with open(tmp, 'w') as f:
                    json.dump(self.levels, f)
                os.replace(tmp, self.path)
            except OSError as e:
                log.warning('could not save blind positions to %s: %s', self.path, e)


def build_driver(settings, line, positions):
    """Make the HAP-python driver with one bridge and a window covering per blind."""
    from pyhap.accessory import Accessory, Bridge
    from pyhap.accessory_driver import AccessoryDriver
    from pyhap.const import CATEGORY_WINDOW_COVERING

    class Blind(Accessory):
        category = CATEGORY_WINDOW_COVERING

        def __init__(self, driver, name, number):
            # The accessory id follows the blind number, so the Home app keeps
            # each blind's room and settings when the list in config.yaml is
            # reordered or grows.
            super().__init__(driver, name, aid=AID_BASE + int(number))
            self.number = number
            self.arrival = None
            self.last_sent = (None, 0.0)   # (level, time.monotonic())
            self.turn = threading.Lock()   # the Home app and the web UI, one at a time
            position = LEVEL_POSITION[positions.get(number)]
            self.set_info_service(manufacturer='MechoShade (MechoNet)', model='MNI blind',
                                  serial_number=f'blind-{number}')
            svc = self.add_preload_service('WindowCovering')
            self.current = svc.configure_char('CurrentPosition')
            self.target = svc.configure_char('TargetPosition', setter_callback=self.move)
            self.state = svc.configure_char('PositionState')
            # configure_char skips a value of 0, so set them here.
            self.current.set_value(position, should_notify=False)
            self.target.set_value(position, should_notify=False)
            self.state.set_value(STOPPED, should_notify=False)

        def move(self, value, who='Home app', repeat=False):
            """Send the blind to the level nearest to a position (0-100).

            repeat: send it even if the blind was sent the same level just now.
            """
            with self.turn:
                level = nearest_level(value)
                position = LEVEL_POSITION[level]
                last_level, last_time = self.last_sent
                if not repeat and level == last_level and time.monotonic() - last_time < REPEAT_WINDOW_S:
                    if self.target.get_value() != position:
                        self.target.set_value(position)
                    return
                try:
                    line.send(command(self.number, level))
                except OSError as e:
                    log.error('%s: blind %s (%s): could not reach the board at %s: %s', who,
                              self.display_name, self.number, line.path, e)
                    raise   # the Home app shows the blind as not responding
                self.last_sent = (level, time.monotonic())
                log.info('%s: blind %s (%s) -> %s', who, self.display_name, self.number, level)
                positions.set(self.number, level)
                if self.target.get_value() != position:
                    self.target.set_value(position)
                now = self.current.get_value()
                self.state.set_value(STOPPED if now == position else (OPENING if position > now else CLOSING))
                if self.arrival:
                    self.arrival.cancel()
                self.arrival = threading.Timer(settings['travel_s'], self.arrived, args=(position,))
                self.arrival.daemon = True
                self.arrival.start()

        def arrived(self, position):
            self.current.set_value(position)
            self.state.set_value(STOPPED)

    driver = AccessoryDriver(port=settings['hap_port'], persist_file=settings['state_file'])
    bridge = Bridge(driver, 'Blinds')
    bridge.set_info_service(manufacturer='BioNanomics', model='Blinds bridge')
    blinds = []
    for name, number in settings['blinds']:
        blind = Blind(driver, name, number)
        bridge.add_accessory(blind)
        blinds.append(blind)
    driver.add_accessory(bridge)
    return driver, blinds


class WebBlinds:
    """What the web UI can do with the blinds. It moves them the same way as the Home app."""

    def __init__(self, line, blinds, positions):
        self.line = line
        self.positions = positions
        self.by_number = {blind.number: blind for blind in blinds}

    def port_is_there(self):
        """False when PtyServer is not running. A Pico that is offline is not noticed: its
        port stays, and what is written to it is lost."""
        return os.path.exists(self.line.path)

    def last_sent(self, number):
        """The level a blind was last sent, None if it was never sent one."""
        return self.positions.get(number, None)

    def move(self, number, level, who):
        """Raises OSError when the command could not be written.

        A second tap is no slider drag: the blind did not move, so it is sent again."""
        self.by_number[number].move(LEVEL_POSITION[level], who, repeat=True)


def refresh_loop(settings, line, positions, stop):
    """Resend each blind's level every RefreshMinutes (0: never).

    For the case Mecho support described (blinds rolling up on their own when
    "A" commands are not repeated); off unless config.yaml turns it on.
    """
    period = settings['refresh_min'] * 60
    while period and not stop.wait(period):
        for _, number in settings['blinds']:
            try:
                line.send(command(number, positions.get(number)))
            except OSError as e:
                log.warning('refresh of blind %s skipped: %s', number, e)


def main(argv=None):
    logging.basicConfig(level=logging.INFO, format='%(levelname)s %(name)s: %(message)s')
    ap = argparse.ArgumentParser(description='HomeKit bridge for the blinds')
    ap.add_argument('--config', default='/opt/blinds-bridge/config.yaml')
    ap.add_argument('--check', action='store_true',
                    help='check the config, print the serial port it names, and exit')
    ap.add_argument('--set-login', metavar='WORKPLACE',
                    help='ask for the username and password of a workplace in the web UI, and exit')
    args = ap.parse_args(argv)
    try:
        settings = bridge_settings(bridge_config.load(args.config))
    except (OSError, ValueError) as e:
        log.error('%s', e)
        return 2
    if args.check:
        print(settings['port'])
        return 0
    if args.set_login:
        return web_ui.set_login(settings['web'], args.set_login)
    line = SerialLine(settings['port'])
    positions = Positions(settings['positions_file'])
    driver, blinds = build_driver(settings, line, positions)
    log.info('bridge for %d blind(s) on %s, HomeKit port %d', len(settings['blinds']),
             settings['port'], settings['hap_port'])
    if not driver.state.paired:
        log.info('not paired yet: in the Home app, Add Accessory -> More options -> Blinds, '
                 'setup code %s', driver.state.pincode.decode())
    stop = threading.Event()
    threading.Thread(target=refresh_loop, args=(settings, line, positions, stop), daemon=True).start()
    web = web_ui.start(settings['web'], WebBlinds(line, blinds, positions))
    signal.signal(signal.SIGTERM, driver.signal_handler)
    driver.start()
    stop.set()
    if web:
        web.shutdown()
        web.server_close()
    return 0


if __name__ == '__main__':
    sys.exit(main())
