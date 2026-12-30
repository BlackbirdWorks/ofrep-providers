'use strict';

// Client of the control API (docs/control.md of the repository) that the harness of the relay provides. Every call
// returns once its effect is visible to the clients of the relays.

const base = () => process.env.RELAY_CONTROL_URL.replace(/\/+$/, '');

async function call(method, path, body) {
  const response = await fetch(`${base()}${path}`, {
    method,
    headers: body === undefined ? {} : { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
    signal: AbortSignal.timeout(45000),
  });
  const text = await response.text();
  if (!response.ok) {
    throw new Error(`control ${method} ${path}: ${response.status} ${text}`);
  }
  return JSON.parse(text);
}

const health = () => call('GET', '/v1/health');

// publish replaces the store by the flag sets of a publish step: each names a document of sequences.json and its keys.
const publish = (documents, sets) => call('PUT', '/v1/store', {
  flagSets: sets.map(({ name, document, keys }) => {
    if (documents[document] === undefined) {
      throw new Error(`unknown flag document ${document}`);
    }
    return { name, apiKeys: keys, flags: documents[document] };
  }),
});

// startRelays replaces the relays and returns the URL of each by name.
async function startRelays(relays) {
  const answer = await call('PUT', '/v1/relays', { relays });
  return Object.fromEntries(answer.relays.map(({ name, url }) => [name, url]));
}

const streamsRegistered = (relay, transport, count) => call(
  'GET', `/v1/relays/${encodeURIComponent(relay)}/streams?transport=${transport}&count=${count}`,
);

module.exports = { health, publish, startRelays, streamsRegistered };

// selfcheck runs one round of the calls against a control service.
async function selfcheck() {
  await health();
  await publish({ d: 'flag: {variations: {on: true}, defaultRule: {variation: on}}\n' }, [{ name: 's', document: 'd', keys: [] }]);
  const relays = await startRelays([{ name: 'a', follow: true }]);
  const response = await fetch(`${relays.a}/ofrep/v1/evaluate/flags`, {
    method: 'POST', body: JSON.stringify({ context: { targetingKey: 'u' } }),
  });
  const { flags } = await response.json();
  if (flags.map((flag) => flag.key).join() !== 'flag') {
    throw new Error(`unexpected bulk answer: ${JSON.stringify(flags)}`);
  }
  await startRelays([]);
  console.log('control selfcheck ok');
}

if (require.main === module && process.argv[2] === 'selfcheck') {
  selfcheck().catch((err) => {
    console.error(err.message);
    process.exit(1);
  });
}
