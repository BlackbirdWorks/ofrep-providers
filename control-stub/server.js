'use strict';

// Reference of the control API (docs/control.md) for the self-check of the suites. The "relay" behind it is a fake: it
// lists the flag keys of the store in a bulk answer and nothing else. No rules, no keys, no tags, no streams.

const http = require('node:http');

const PORT = Number(process.env.PORT || 8080);
const PUBLIC_URL = () => (process.env.PUBLIC_URL || `http://127.0.0.1:${PORT}`).replace(/\/+$/, '');

let flagSets = [];
let lastModified = 0;
let relays = [];

// flag keys are the top level keys of the flag file
const keysOf = (yaml) => [...String(yaml).matchAll(/^([A-Za-z0-9_-]+):/gm)].map((match) => match[1]);

const reply = (res, status, body) => {
  res.writeHead(status, { 'Content-Type': 'application/json' });
  res.end(JSON.stringify(body));
};

async function readBody(req) {
  let text = '';
  for await (const chunk of req) {
    text += chunk;
  }
  return JSON.parse(text || '{}');
}

async function handle(req, res) {
  const { pathname } = new URL(req.url, 'http://stub');
  const route = `${req.method} ${pathname}`;
  console.log(route);
  if (route === 'GET /v1/health') {
    return reply(res, 200, { status: 'ok' });
  }
  if (route === 'PUT /v1/store') {
    const body = await readBody(req);
    if (!Array.isArray(body.flagSets)) {
      return reply(res, 400, { error: 'flagSets is required' });
    }
    flagSets = body.flagSets;
    lastModified = Math.max(Math.floor(Date.now() / 1000), lastModified + 1);
    return reply(res, 200, { lastModified });
  }
  if (route === 'PUT /v1/relays') {
    const body = await readBody(req);
    if (!Array.isArray(body.relays)) {
      return reply(res, 400, { error: 'relays is required' });
    }
    relays = body.relays.map(({ name }) => ({ name, url: `${PUBLIC_URL()}/relays/${encodeURIComponent(name)}` }));
    return reply(res, 200, { relays });
  }
  if (req.method === 'POST' && /^\/relays\/[^/]+\/ofrep\/v1\/evaluate\/flags$/.test(pathname)) {
    return reply(res, 200, { flags: flagSets.flatMap((set) => keysOf(set.flags)).map((key) => ({ key })) });
  }
  // streams and exporter events need a relay: the stub refuses them
  return reply(res, 501, { error: `the stub does not implement ${route}` });
}

http.createServer((req, res) => {
  handle(req, res).catch((err) => reply(res, 400, { error: err.message }));
}).listen(PORT);

process.on('SIGTERM', () => process.exit(0));
