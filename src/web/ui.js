'use strict';

const POLL_MS = 2000;
const base = location.pathname.replace(/\/+$/, '');
const $ = (id) => document.getElementById(id);
const tiles = new Map();   // blind number -> tile
let signedIn = false;
let asking = false;        // one poll at a time
let connected = true;      // whether the blinds port was there, last time
let changes = 0;           // counts changes: a poll that began before one is out of date

function say(text) {
  if ($('message').textContent !== text) $('message').textContent = text;
  $('message').hidden = !text;
}

async function call(path, body) {
  const options = { cache: 'no-store', signal: AbortSignal.timeout(20000) };
  if (body) {
    options.method = 'POST';
    options.headers = { 'Content-Type': 'application/json' };
    options.body = JSON.stringify(body);
  }
  const answer = await fetch(base + path, options);
  return { status: answer.status, body: await answer.json() };
}

function showLogin(text) {
  signedIn = false;
  tiles.clear();
  $('blinds').replaceChildren();
  $('blinds').hidden = $('logout').hidden = $('note').hidden = true;
  $('login').hidden = false;
  say(text);
}

const LEVELS = [['UP', 'Up'], ['G1', '75 %'], ['G2', '50 %'], ['G3', '25 %'], ['DN', 'Down']];   // how far open
const WORDS = Object.fromEntries(LEVELS);

function makeTile(blind) {
  const item = $('blind').content.firstElementChild.cloneNode(true);
  const tile = {
    blind: blind.blind, name: blind.name, sent: null, sending: false, next: null, item,
    text: item.querySelector('.sent'), buttons: new Map(),
  };
  item.querySelector('.name').textContent = blind.name;
  item.querySelector('.levels').setAttribute('aria-label', blind.name);
  for (const [level, word] of LEVELS) {
    const button = document.createElement('button');
    button.type = 'button';
    button.textContent = word;
    button.setAttribute('aria-label', `${blind.name}, ${word}`);
    button.addEventListener('click', () => change(tile, level));
    item.querySelector('.levels').append(button);
    tile.buttons.set(level, button);
  }
  $('blinds').append(item);
  return tile;
}

function showBlinds(state) {
  if (state.port && !connected) say('');   // they are back: the old error is over
  connected = state.port;
  for (const blind of state.blinds) {
    if (!tiles.has(blind.blind)) tiles.set(blind.blind, makeTile(blind));
    const tile = tiles.get(blind.blind);
    tile.sent = blind.sent;
    if (!tile.sending) draw(tile);
  }
  $('blinds').hidden = $('logout').hidden = $('note').hidden = false;
  $('login').hidden = true;
}

function draw(tile) {
  tile.text.textContent = !connected ? 'Not connected' : tile.sent ? `Last sent: ${WORDS[tile.sent]}` : 'Nothing sent yet';
  tile.item.classList.toggle('lost', !connected);
  for (const [level, button] of tile.buttons) {
    button.setAttribute('aria-pressed', String(connected && level === tile.sent));
    button.disabled = !connected;
  }
}

async function change(tile, level) {
  tile.next = level;          // while one is under way, only the newest is kept
  if (tile.sending) return;
  tile.sending = true;
  say('');
  while (tile.next && signedIn) {
    const now = tile.next;
    tile.next = null;
    changes += 1;
    tile.text.textContent = `Sending: ${WORDS[now]}…`;
    try {
      const { status, body } = await call(`/blinds/${tile.blind}`, { level: now });
      if (status === 401) return showLogin('Please sign in again.');
      if (!signedIn) return;
      if (body.blinds) showBlinds(body);
      if (status !== 200 && !tile.next) say(body.error);
    } catch {
      say(`${tile.name}: the blinds program cannot be reached, so the command may not have been sent.`);
    }
    changes += 1;
  }
  tile.sending = false;
  draw(tile);
}

let unreachable = false;

async function refresh() {
  if (asking) return;
  asking = true;
  const before = changes;
  try {
    const { status, body } = await call('/blinds');
    if (unreachable) {
      unreachable = false;
      say('');
    }
    if (status === 401) {
      if (signedIn) showLogin('Please sign in again.');
      else if ($('login').hidden) showLogin('');
    } else if (status !== 200) {
      say(body.error);
    } else if (before === changes) {
      signedIn = true;
      showBlinds(body);
    }
  } catch {
    unreachable = true;
    say('The blinds program cannot be reached.');
    connected = false;
    for (const tile of tiles.values()) if (!tile.sending) draw(tile);
  } finally {
    asking = false;
  }
}

$('login').addEventListener('submit', async (event) => {
  event.preventDefault();
  const button = $('login').querySelector('button');
  button.disabled = true;
  say('');
  try {
    const { status, body } = await call('/login', { username: $('username').value, password: $('password').value });
    if (status === 200) {
      $('password').value = '';
      signedIn = true;
      await refresh();
    } else {
      say(body.error);
    }
  } catch {
    say('The blinds program cannot be reached.');
  }
  button.disabled = false;
});

$('logout').addEventListener('click', async () => {
  try {
    await call('/logout', {});
    showLogin('');
  } catch {
    say('Not signed out: the blinds program cannot be reached.');
  }
});

document.addEventListener('visibilitychange', () => {
  if (!document.hidden) refresh();
});
setInterval(() => {
  if (!document.hidden && (signedIn || unreachable)) refresh();
}, POLL_MS);
refresh();
