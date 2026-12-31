#!/usr/bin/env bash
# The checks run.sh makes inside the container.
set -euo pipefail
N=blinds-bridge
PORTS=/opt/remote-serial-pico/ports
fail() { echo "FAIL  $*"; exit 1; }
wait_for() { for _ in $(seq 20); do if "$@"; then return 0; fi; sleep 1; done; return 1; }

echo "== first run: installs, but does not start without a config"
bash /repo/install.sh
[ ! -e /etc/systemd/system/$N.service ] || fail "a unit was written before the config was ready"

echo "== a port as remote-serial-pico-v2 makes it: rspico's, mode 0660"
useradd --system --user-group rspico
install -d -o rspico -g rspico -m 755 $PORTS
systemd-run -q --unit=fake-port python3 -c "import os, time; m, s = os.openpty(); os.symlink(os.ttyname(s), '$PORTS/Blinds_pico'); time.sleep(9999)"
wait_for test -e $PORTS/Blinds_pico || fail "no test port"
chown rspico:rspico "$(readlink -f $PORTS/Blinds_pico)"
chmod 660 "$(readlink -f $PORTS/Blinds_pico)"
echo 'Blind.Drew: 20' >> /opt/$N/config.yaml

echo "== second run: starts it"
bash /repo/install.sh
wait_for test -e /var/lib/$N/$N.state || fail "no pairing file"
sleep 3
bash /repo/install.sh doctor
[ "$(systemctl show -p NRestarts --value $N)" = 0 ] || fail "the service restarted by itself"
ss -ltn | grep -q ':51826 ' || fail "not listening on 51826"
journalctl -u $N | grep -q 'setup code' || fail "no setup code in the journal"
# This bridge writes only when a blind moves, so open the port as the service would.
setpriv --reuid=$N --regid=$N --groups="$(systemctl show -p SupplementaryGroups --value $N)" \
    python3 -c "import os; os.write(os.open('$PORTS/Blinds_pico', os.O_WRONLY | os.O_NOCTTY), b'x')" || fail "the service cannot open the port"

echo "== running it again keeps the config and the pairing"
before=$(cat /opt/$N/config.yaml; python3 -c "import json; print(json.load(open('/var/lib/$N/$N.state'))['private_key'])")
bash /repo/install.sh
sleep 3
bash /repo/install.sh doctor
after=$(cat /opt/$N/config.yaml; python3 -c "import json; print(json.load(open('/var/lib/$N/$N.state'))['private_key'])")
[ "$before" = "$after" ] || fail "config or pairing changed"

echo "== web UI: off by default, then on with a certificate and a login"
[ -z "$(ss -Hltn 'sport = :8444')" ] || fail "the web UI runs without WebPort"
openssl req -x509 -newkey rsa:2048 -nodes -days 2 -subj /CN=test -keyout /opt/$N/web.key -out /opt/$N/web.crt 2>/dev/null
chown root:$N /opt/$N/web.key; chmod 640 /opt/$N/web.key
cp /opt/$N/config.yaml /tmp/config.before
printf 'WebPort: 8444\nWebCert: /opt/%s/web.crt\nWebKey: /opt/%s/web.key\nWorkplace.desk-1: Drew\n' $N $N >> /opt/$N/config.yaml
bash /repo/install.sh
sleep 3
if bash /repo/install.sh doctor; then fail "doctor missed that there is no login"; fi
word=$(head -c 12 /dev/urandom | base64)          # made up here, for this test only
printf 'tester\n%s\n%s\n' "$word" "$word" | bash /repo/install.sh login desk-1
bash /repo/install.sh doctor
if grep -F "$word" /var/lib/$N/web-logins.json; then fail "the password itself was stored"; fi
python3 - "$word" <<'EOF' || fail "the web UI does not work as a service"
import json, ssl, sys, urllib.error, urllib.request
tls = ssl.create_default_context(cafile='/opt/blinds-bridge/web.crt')
tls.check_hostname = False
def ask(path, body=None, cookie=''):
    r = urllib.request.Request('https://127.0.0.1:8444/w/desk-1' + path, json.dumps(body).encode() if body else None,
                               {'Content-Type': 'application/json', 'Cookie': cookie})
    return urllib.request.urlopen(r, context=tls)
assert b'/ui.js' in ask('').read()
try:
    sys.exit(f'without signing in: {ask("/blinds").read()}')
except urllib.error.HTTPError as e:
    assert e.code == 401, e.code
cookie = ask('/login', {'username': 'tester', 'password': sys.argv[1]}).headers['Set-Cookie'].split(';')[0]
answer = json.load(ask('/blinds/20', {'level': 'G2'}, cookie))
assert answer == {'port': True, 'blinds': [{'blind': '20', 'name': 'Drew', 'sent': 'G2'}]}, answer
EOF
cp /tmp/config.before /opt/$N/config.yaml
bash /repo/install.sh
sleep 3

echo "== doctor notices a stopped service"
systemctl stop $N
if bash /repo/install.sh doctor; then fail "doctor missed it"; fi

echo "== uninstall keeps config and pairing"
bash /repo/install.sh uninstall
[ ! -e /etc/systemd/system/$N.service ] || fail "unit left behind"
[ -e /opt/$N/config.yaml ] || fail "config removed"
[ -e /var/lib/$N/$N.state ] || fail "pairing removed"
echo "ALL PASS"
