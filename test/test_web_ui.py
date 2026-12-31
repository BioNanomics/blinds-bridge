"""The web UI: its sign-in, and the whole program with a browser's requests, HomeKit and
the simulated blinds of fake_mni.py together."""
import http.client
import io
import json
import os
import shutil
import socket
import ssl
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, '..', 'src')]
import blinds_bridge as bb  # noqa: E402
import fake_mni  # noqa: E402
import web_ui  # noqa: E402

try:
    import pyhap  # noqa: F401
    HAVE_PYHAP = True
except ImportError:
    HAVE_PYHAP = False

USER = 'someone'
PASSWORD = 'only for this test'
QUICK = {'n': 2, 'r': 8, 'p': 1}     # the real one takes long on purpose
BLINDS = {'Port': '/dev/x', 'Blind.Left': 1, 'Blind.Middle': 2, 'Blind.Right': 3}


def wait_for(cond, timeout=8.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False


class Settings(unittest.TestCase):
    def web(self, **more):
        cfg = {**BLINDS, 'WebPort': 8444, 'Workplace.desk-1': 'Right, Middle, Left'}
        cfg.update({k.replace('__', '.').replace('_', '-'): v for k, v in more.items()})
        return bb.bridge_settings({k: v for k, v in cfg.items() if v is not None})['web']

    def test_off_without_a_port(self):
        self.assertIsNone(self.web(WebPort=None))

    def test_a_workplace_has_its_blinds_in_the_order_of_its_line(self):
        self.assertEqual(self.web(Workplace__desk_2='Left')['workplaces'], {
            'desk-1': [('Right', '03'), ('Middle', '02'), ('Left', '01')],
            'desk-2': [('Left', '01')]})

    def test_mistakes_are_named(self):
        for wrong, text in (({'Workplace__desk_1': 'Right, Garden'}, 'no blind .Garden'),
                            ({'Workplace__desk_1': 'Right, Right'}, 'twice'),
                            ({'Workplace__desk_1': ''}, 'no blind'),
                            ({'Workplace__Desk 1': 'Right'}, 'a-z'),
                            ({'Workplace__desk_1': None}, 'needs a workplace'),
                            ({'WebPort': 51826}, 'HomeKitPort'),
                            ({'WebPort': 80}, 'WebPort'),
                            ({'WebSignInHours': 0}, 'WebSignInHours'),
                            ({'WebCert': '/x'}, 'both')):
            with self.subTest(wrong), self.assertRaisesRegex(ValueError, text):
                self.web(**wrong)


class SignIn(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = os.path.join(tmp.name, 'web-logins.json')
        self.now = 1000.0
        self.logins = web_ui.Logins(self.path)

    def test_only_a_hash_is_kept_and_only_the_service_can_read_it(self):
        self.logins.set('desk-1', USER, PASSWORD)     # with the real scrypt settings
        self.logins.set('desk-2', USER, PASSWORD)
        with open(self.path) as f:
            text = f.read()
        self.assertNotIn(PASSWORD, text)
        self.assertEqual(stat.S_IMODE(os.stat(self.path).st_mode), 0o600)
        one, two = self.logins.get('desk-1'), self.logins.get('desk-2')
        self.assertNotEqual(one['hash'], two['hash'], 'each has its own salt')
        self.assertTrue(self.logins.right(one, USER, PASSWORD))
        self.assertFalse(self.logins.right(one, USER, PASSWORD + ' '))
        self.assertFalse(self.logins.right(one, 'other', PASSWORD))

    def test_too_many_wrong_tries_from_one_device(self):
        tries = web_ui.Tries(lambda: self.now)
        for _ in range(web_ui.DEVICE_TRIES):
            self.assertIsNotNone(tries.start('phone', 'desk-1')[0])
            self.now += 1
        self.assertEqual(tries.start('phone', 'desk-1'), (None, web_ui.WINDOW_S - web_ui.DEVICE_TRIES + 1))
        self.assertIsNone(tries.start('phone', 'desk-2')[0], 'whichever workplace')
        self.assertIsNotNone(tries.start('other', 'desk-1')[0])
        self.now += web_ui.WINDOW_S
        self.assertIsNotNone(tries.start('phone', 'desk-1')[0])

    def test_too_many_wrong_tries_from_many_devices(self):
        tries = web_ui.Tries(lambda: self.now)
        for n in range(web_ui.WORKPLACE_TRIES):
            self.assertIsNotNone(tries.start(f'phone {n}', 'desk-1')[0])
        self.assertIsNone(tries.start('one more', 'desk-1')[0])
        self.assertIsNotNone(tries.start('one more', 'desk-2')[0])
        self.assertEqual(len(tries.wrong), web_ui.WORKPLACE_TRIES + 1, 'refused tries take no memory')

    def test_a_right_one_does_not_count(self):
        tries = web_ui.Tries(lambda: self.now)
        for _ in range(web_ui.DEVICE_TRIES * 2):
            tries.right(tries.start('phone', 'desk-1')[0])
        self.assertEqual(tries.wrong, [])

    def test_a_sign_in_ends(self):
        with mock.patch.object(web_ui, 'SCRYPT', QUICK):
            self.logins.set('desk-1', USER, PASSWORD)
            sessions = web_ui.Sessions(self.logins, 12, lambda: self.now)
            start = lambda: sessions.start('desk-1', self.logins.get('desk-1'))  # noqa: E731
            token = start()
            self.assertTrue(sessions.valid('desk-1', token))
            self.assertFalse(sessions.valid('desk-2', token), 'of another workplace')
            self.assertFalse(sessions.valid('desk-1', ''))
            self.assertNotIn(token, repr(sessions.open))
            self.now += 12 * 3600
            self.assertFalse(sessions.valid('desk-1', token), 'after 12 hours')
            token = start()
            self.assertEqual(len(sessions.open), 1, 'the old one is forgotten')
            sessions.end(token)
            self.assertFalse(sessions.valid('desk-1', token), 'signed out')
            token = start()
            self.logins.set('desk-1', USER, PASSWORD)
            self.assertFalse(sessions.valid('desk-1', token), 'the login was set again')
            first = start()
            for _ in range(web_ui.MAX_SESSIONS):
                last = start()
            self.assertFalse(sessions.valid('desk-1', first))
            self.assertTrue(sessions.valid('desk-1', last))

    def test_set_login_asks_for_a_good_password(self):
        settings = {'workplaces': {'desk-1': []}, 'logins_file': self.path}

        def run(workplace, *passwords):
            with mock.patch('builtins.input', return_value=f' {USER} '), \
                 mock.patch.object(web_ui.getpass, 'getpass', side_effect=passwords), \
                 mock.patch('sys.stdout', io.StringIO()), mock.patch('sys.stderr', io.StringIO()):
                return web_ui.set_login(settings, workplace)

        self.assertEqual(run('desk-9'), 2)
        self.assertEqual(run('desk-1', 'short', 'short'), 1)
        self.assertEqual(run('desk-1', PASSWORD, PASSWORD + 'x'), 1)
        self.assertFalse(os.path.exists(self.path))
        self.assertEqual(run('desk-1', PASSWORD, PASSWORD), 0)
        self.assertTrue(self.logins.right(self.logins.get('desk-1'), USER, PASSWORD))
        with open(self.path, 'w') as f:
            f.write('damaged')
        self.assertEqual(run('desk-1', PASSWORD, PASSWORD), 1, 'the other logins are not thrown away')


class Browser:
    """A browser at the page of one workplace: keeps the cookie, one connection per request."""

    def __init__(self, port, workplace='desk-1', tls=None):
        self.port, self.workplace, self.tls, self.cookie, self.headers = port, workplace, tls, '', None

    def ask(self, path, body=None, method=None, workplace=None, **headers):
        connection = (http.client.HTTPSConnection('127.0.0.1', self.port, timeout=15, context=self.tls) if self.tls
                      else http.client.HTTPConnection('127.0.0.1', self.port, timeout=15))
        data = body if isinstance(body, (bytes, type(None))) else json.dumps(body).encode()
        sent = {'Content-Type': 'application/json', 'Cookie': self.cookie,
                **{k.replace('_', '-'): v for k, v in headers.items()}}
        connection.request(method or ('GET' if body is None else 'POST'),
                           f'/w/{workplace or self.workplace}{path}', data, sent)
        answer = connection.getresponse()
        text = answer.read()
        connection.close()
        self.headers = answer.headers
        if 'Set-Cookie' in answer.headers:
            self.cookie = answer.headers['Set-Cookie'].split(';')[0]
        return answer.status, json.loads(text) if answer.headers.get_content_type() == 'application/json' else text

    def sign_in(self, username=USER, password=PASSWORD):
        return self.ask('/login', {'username': username, 'password': password})[0]


@unittest.skipUnless(HAVE_PYHAP, 'HAP-python not installed')
class WebUi(unittest.TestCase):
    """The whole program, main(), with the web UI."""

    def setUp(self):
        for patch in (mock.patch.object(web_ui, 'SCRYPT', QUICK), mock.patch.object(bb, 'COMMAND_GAP_S', 0),
                      mock.patch.object(bb.signal, 'signal'),   # main() is not in the main thread here
                      mock.patch.object(fake_mni, 'print', lambda *a, **k: None, create=True)):
            patch.start()
            self.addCleanup(patch.stop)
        bb.logging.disable(bb.logging.CRITICAL)
        self.addCleanup(bb.logging.disable, bb.logging.NOTSET)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.card = fake_mni.FakeMni(os.path.join(self.dir, 'ports', 'Blinds_pico'),
                                     {'01': 'Left', '02': 'Middle', '03': 'Right'})
        self.addCleanup(self.card.stop)

    def open_web(self, *more):
        """Start the program, and give a browser at desk-1, signed in unless there are more settings."""
        ports = []
        for _ in range(2):
            with socket.socket() as s:
                s.bind(('127.0.0.1', 0))
                ports.append(s.getsockname()[1])
        self.web_port = ports[0]
        config = os.path.join(self.dir, 'config.yaml')
        with open(config, 'w') as f:
            f.write('\n'.join([f'Port: {self.card.link}', f'StateFile: {self.dir}/hap.state', f'HomeKitPort: {ports[1]}',
                               'TravelSeconds: 0', 'Blind.Left: 1', 'Blind.Middle: 2', 'Blind.Right: 3',
                               f'WebPort: {self.web_port}', 'Workplace.desk-1: Right, Middle, Left',
                               'Workplace.desk-2: Left', *more]) + '\n')
        self.logins = web_ui.Logins(os.path.join(self.dir, 'web-logins.json'))
        self.logins.set('desk-1', USER, PASSWORD)
        self.logins.set('desk-2', USER, PASSWORD + ' 2')
        built, real = [], bb.build_driver

        def build(*args):
            driver, blinds = real(*args)
            driver.advertise = False   # no stand-in "Blinds" in the Home app of whoever runs this
            built.append((driver, blinds))
            return built[0]

        with mock.patch.object(bb, 'build_driver', build):
            thread = threading.Thread(target=bb.main, args=(['--config', config],), daemon=True)
            thread.start()
            self.assertTrue(wait_for(lambda: built and built[0][0].loop.is_running()))
        driver, blinds = built[0]
        self.blinds = {blind.number: blind for blind in blinds}

        def stop():
            driver.signal_handler(15, None)
            thread.join(10)
            self.assertFalse(thread.is_alive(), 'the program did not stop')
        self.addCleanup(stop)
        browser = Browser(self.web_port)
        if not more:
            self.assertTrue(wait_for(lambda: self.listening()))
            self.assertEqual(browser.sign_in(), 200)
        return browser

    def listening(self):
        try:
            socket.create_connection(('127.0.0.1', self.web_port), 1).close()
            return True
        except OSError:
            return False

    def arrived(self):
        """The commands that reached the card since the last call."""
        for _ in range(3):
            self.card.read(0.02)
        got, self.card.commands = self.card.commands, []
        return got

    def test_shows_the_blinds_of_the_workplace_in_order_with_what_was_last_sent(self):
        web = self.open_web()
        self.assertEqual(web.ask('/blinds'), (200, {'port': True, 'blinds': [
            {'blind': '03', 'name': 'Right', 'sent': None}, {'blind': '02', 'name': 'Middle', 'sent': None},
            {'blind': '01', 'name': 'Left', 'sent': None}]}))
        self.blinds['02'].target.client_update_value(50)     # in the Home app
        self.assertEqual([b['sent'] for b in web.ask('/blinds')[1]['blinds']], [None, 'G2', None])

    def test_every_level_reaches_the_blind_and_the_home_app(self):
        web = self.open_web()
        for level, position in bb.LEVELS:
            for number in ('03', '02', '01'):
                with self.subTest(level=level, number=number):
                    status, state = web.ask(f'/blinds/{number}', {'level': level})
                    self.assertEqual((status, {b['blind']: b['sent'] for b in state['blinds']}[number]), (200, level))
                    self.assertEqual(self.arrived(), [f'#255.{number}.255.A={level}'])
                    self.assertEqual(self.blinds[number].target.get_value(), position)
        self.assertTrue(wait_for(lambda: self.blinds['01'].current.get_value() == 100))

    def test_a_second_tap_is_sent_again(self):
        web = self.open_web()
        for _ in range(2):
            self.assertEqual(web.ask('/blinds/01', {'level': 'UP'})[0], 200)
        self.assertEqual(self.arrived(), ['#255.01.255.A=UP'] * 2)

    def test_nothing_without_signing_in(self):
        self.open_web()
        stranger = Browser(self.web_port)
        for cookie in ('', 'blinds=', 'blinds=made-up', 'blinds="', 'lights=1'):
            stranger.cookie = cookie
            for path, body in (('/blinds', None), ('/blinds/03', {'level': 'UP'}), ('/blinds/99', {'level': 'UP'})):
                with self.subTest(cookie=cookie, path=path):
                    self.assertEqual(stranger.ask(path, body), (401, {'error': 'Please sign in.'}))
        self.assertEqual(self.arrived(), [])
        status, page = stranger.ask('')
        self.assertEqual(status, 200)
        self.assertNotIn(b'Middle', page)
        self.assertEqual(stranger.ask('/blinds', workplace='desk-9')[0], 404)
        self.assertEqual(stranger.ask('/../blinds_bridge.py')[0], 404)

    def test_only_the_blinds_of_the_own_workplace(self):
        one = self.open_web()
        two = Browser(self.web_port, 'desk-2')
        self.assertEqual(two.sign_in(), 401, 'the password of desk-1')
        self.assertEqual(two.sign_in(password=PASSWORD + ' 2'), 200)
        self.assertEqual([b['name'] for b in two.ask('/blinds')[1]['blinds']], ['Left'])
        self.assertEqual(two.ask('/blinds/03', {'level': 'UP'})[0], 403)
        self.assertEqual(two.ask('/blinds/03', {'level': 'UP'}, workplace='desk-1')[0], 401)
        self.assertEqual(one.ask('/blinds', workplace='desk-2')[0], 401)
        self.assertEqual(self.arrived(), [])
        self.assertEqual(two.ask('/blinds/01', {'level': 'UP'})[0], 200)

    def test_wrong_sign_ins_are_limited(self):
        signed_in = self.open_web()
        statuses = []
        threads = [threading.Thread(target=lambda: statuses.append(Browser(self.web_port).sign_in(password='wrong')))
                   for _ in range(12)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(sorted(statuses), [401] * 5 + [429] * 7)
        self.assertEqual(Browser(self.web_port).sign_in(), 429, 'the right one has to wait too')
        self.assertEqual(signed_in.ask('/blinds')[0], 200, 'who is signed in goes on')

    def test_signing_out_and_a_new_login(self):
        web = self.open_web()
        cookie = web.cookie
        self.assertEqual(web.ask('/logout', {})[0], 200)
        web.cookie = cookie
        self.assertEqual(web.ask('/blinds')[0], 401, 'the old cookie is worth nothing')
        self.assertEqual(web.sign_in(), 200)
        self.logins.set('desk-1', USER, PASSWORD + ' new')
        self.assertEqual(web.ask('/blinds')[0], 401)
        self.assertEqual(web.sign_in(password=PASSWORD + ' new'), 200)

    def test_what_is_not_understood_is_not_sent(self):
        web = self.open_web()
        for body in ({}, {'level': 'up'}, {'level': 50}, {'level': ['UP']}, {'level': 'UP', 'x': 1}, {'level': 'UP\r#'}, [], b'{'):
            with self.subTest(body):
                self.assertEqual(web.ask('/blinds/03', body)[0], 400)
        self.assertEqual(web.ask('/blinds/03', b' ' * (web_ui.MAX_BODY + 1))[0], 413)
        self.assertEqual(web.ask('/blinds/03', {'level': 'UP'}, Content_Type='text/plain')[0], 415)
        self.assertEqual(web.ask('/blinds/03', {'level': 'UP'}, Origin='https://elsewhere.example')[0], 403)
        self.assertEqual(self.arrived(), [])

    def test_an_error_when_the_port_is_gone(self):
        web = self.open_web()
        self.assertEqual(web.ask('/blinds/03', {'level': 'G2'})[0], 200)
        self.arrived()
        self.card.stop()
        status, state = web.ask('/blinds/03', {'level': 'UP'})
        self.assertEqual((status, state['port'], state['blinds'][0]['sent']), (502, False, 'G2'))
        self.assertRegex(state['error'], 'Right: not sent')
        self.card.start()
        self.assertTrue(web.ask('/blinds')[1]['port'])
        self.assertEqual(web.ask('/blinds/03', {'level': 'UP'})[0], 200)
        self.assertEqual(self.arrived(), ['#255.03.255.A=UP'])

    def test_a_pico_without_power_is_not_noticed(self):
        # Known, and the page says so: the card never answers, and the port stays.
        web = self.open_web()
        self.card.plugged = False
        self.assertEqual(web.ask('/blinds/03', {'level': 'UP'})[0], 200)
        self.assertEqual((self.arrived(), self.card.levels['03']), ([], 'DN'))

    def test_home_app_and_web_ui_together(self):
        web = self.open_web()
        wrong, levels = [], [level for level, _ in bb.LEVELS] * 4

        def from_web():
            for level in levels:
                if web.ask('/blinds/01', {'level': level})[0] != 200:
                    wrong.append(level)

        thread = threading.Thread(target=from_web)
        thread.start()
        for level in reversed(levels):
            self.blinds['01'].target.client_update_value(bb.LEVEL_POSITION[level])
        thread.join()
        self.assertEqual(wrong, [])
        got = self.arrived()
        self.assertTrue(all(fake_mni.COMMAND.match(line) for line in got), 'no two commands run together')
        self.assertGreaterEqual(len(got), len(levels))
        last = got[-1].partition('A=')[2]
        self.assertEqual(web.ask('/blinds')[1]['blinds'][2]['sent'], last)
        self.assertEqual(self.blinds['01'].target.get_value(), bb.LEVEL_POSITION[last])

    def test_a_damaged_certificate_stops_only_the_web_ui(self):
        path = os.path.join(self.dir, 'bad.pem')
        with open(path, 'w') as f:
            f.write('nothing')
        self.open_web(f'WebCert: {path}', f'WebKey: {path}')
        self.assertFalse(self.listening())
        self.blinds['01'].target.client_update_value(100)
        self.assertEqual(self.arrived(), ['#255.01.255.A=UP'])

    @unittest.skipUnless(shutil.which('openssl'), 'openssl not installed')
    def test_encrypted_with_a_certificate(self):
        cert, key = (os.path.join(self.dir, name) for name in ('web.crt', 'web.key'))
        subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '2', '-subj', '/CN=test',
                        '-addext', 'subjectAltName=IP:127.0.0.1', '-keyout', key, '-out', cert],
                       check=True, capture_output=True)
        web = self.open_web(f'WebCert: {cert}', f'WebKey: {key}')
        self.assertTrue(wait_for(self.listening))
        web.tls = ssl.create_default_context(cafile=cert)
        self.assertEqual(web.sign_in(), 200)
        for word in ('Secure', 'HttpOnly', 'SameSite=Strict', 'Path=/w/desk-1'):
            self.assertIn(word, web.headers['Set-Cookie'])
        self.assertEqual(web.ask('/blinds/03', {'level': 'UP'})[0], 200)
        with self.assertRaises((OSError, http.client.HTTPException)):
            Browser(self.web_port).sign_in()

    def test_only_this_computer_without_a_certificate(self):
        web = self.open_web()
        self.assertNotIn('Secure', web.headers['Set-Cookie'])
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(('192.0.2.1', 9))      # sends nothing: only finds our own address
            own = s.getsockname()[0]
        if own.startswith('127.'):
            self.skipTest('no network')
        with self.assertRaises(OSError):
            socket.create_connection((own, self.web_port), 2)


if __name__ == '__main__':
    unittest.main()
