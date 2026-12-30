'use strict';

// The driver of the JavaScript providers: the contract of docs/driver.md over node:http. It asserts nothing.

const fs = require('node:fs');
const http = require('node:http');
const path = require('node:path');
const serverSdk = require('@openfeature/server-sdk');
const webSdk = require('@openfeature/web-sdk');
const { OFREPProvider } = require('@openfeature/ofrep-provider');
const { OFREPWebProvider } = require('@openfeature/ofrep-web-provider');
const { GoFeatureFlagProvider, EvaluationType } = require('@openfeature/go-feature-flag-provider');

/**
 * @typedef {{pollIntervalMs?: number, stream?: boolean, cache?: 'local-cache-first'|'network-first'|'disabled',
 *            timeoutMs?: number, disableDataCollection?: boolean, dataFlushIntervalMs?: number}} Options
 * @typedef {{kind: string, relayUrl: string, apiKey?: string, context?: object, options?: Options}} ClientConfig
 * @typedef {{flagKey: string, type: string, default: any, context?: object}} Evaluation
 * @typedef {{n: number, type: string, flagsChanged?: string[], message?: string, errorCode?: string}} Event
 */

const OPTION_TYPES = {
  pollIntervalMs: 'number',
  stream: 'boolean',
  cache: 'string',
  timeoutMs: 'number',
  disableDataCollection: 'boolean',
  dataFlushIntervalMs: 'number',
};

const goff = (evaluationType) => (config, options) =>
  new GoFeatureFlagProvider({
    endpoint: config.relayUrl,
    apiKey: config.apiKey,
    evaluationType,
    timeout: options.timeoutMs,
    flagChangePollingIntervalMs: options.pollIntervalMs,
    disableDataCollection: options.disableDataCollection,
    dataFlushInterval: options.dataFlushIntervalMs,
  });

const bearer = (apiKey) => (apiKey ? [['Authorization', `Bearer ${apiKey}`]] : []);
const GOFF_OPTIONS = ['timeoutMs', 'disableDataCollection', 'dataFlushIntervalMs'];
const GOFF_PACKAGE = '@openfeature/go-feature-flag-provider';

const KINDS = {
  'ofrep-web': {
    sdk: '@openfeature/ofrep-web-provider',
    web: true,
    options: ['pollIntervalMs', 'stream', 'cache', 'timeoutMs'],
    create: (config, options) =>
      new OFREPWebProvider({
        baseUrl: config.relayUrl,
        headers: bearer(config.apiKey),
        timeoutMs: options.timeoutMs,
        pollInterval: options.pollIntervalMs,
        cacheMode: options.cache,
        changeDetection: options.stream === undefined ? undefined : options.stream ? 'sse' : 'polling',
      }),
  },
  'ofrep-server': {
    sdk: '@openfeature/ofrep-provider',
    options: ['timeoutMs'],
    create: (config, options) =>
      new OFREPProvider({ baseUrl: config.relayUrl, headers: bearer(config.apiKey), timeoutMs: options.timeoutMs }),
  },
  goff: { sdk: GOFF_PACKAGE, options: GOFF_OPTIONS, create: goff(EvaluationType.Remote) },
  'goff-inprocess': {
    sdk: GOFF_PACKAGE,
    options: [...GOFF_OPTIONS, 'pollIntervalMs'],
    create: goff(EvaluationType.InProcess),
  },
};

const packageVersion = (name) =>
  JSON.parse(fs.readFileSync(path.join(__dirname, 'node_modules', name, 'package.json'), 'utf8')).version;

const HEALTH = {
  driver: 'js',
  providers: Object.entries(KINDS).map(([kind, { sdk }]) => ({ kind, sdk, version: packageVersion(sdk) })),
};

class HttpError extends Error {
  constructor(status, code, message, errorClass) {
    super(message);
    Object.assign(this, { status, code, errorClass });
  }
}
const bad = (message) => new HttpError(400, 'BAD_REQUEST', message);

const isObject = (value) => typeof value === 'object' && value !== null && !Array.isArray(value);

// check refuses a body with a missing, unknown or mistyped field. A field ending in ? is optional.
function check(body, fields, where = 'body') {
  if (!isObject(body)) throw bad(`${where} must be an object`);
  const known = new Map(Object.entries(fields).map(([name, type]) => [name.replace('?', ''), type]));
  for (const name of Object.keys(body)) {
    if (!known.has(name)) throw bad(`${where}: unknown field ${name}`);
  }
  for (const [spec, type] of Object.entries(fields)) {
    const name = spec.replace('?', '');
    const value = body[name];
    if (value === undefined) {
      if (!spec.endsWith('?')) throw bad(`${where}: ${name} is required`);
    } else if (type !== 'any' && (type === 'object' ? !isObject(value) : typeof value !== type)) {
      throw bad(`${where}: ${name} must be ${type}`);
    }
  }
}

/** @type {Map<string, object>} */
const clients = new Map();
let instances = 0;

function record(instance, type, details) {
  instance.events.push({
    n: instance.events.length + 1,
    type,
    flagsChanged: details?.flagsChanged,
    message: details?.message,
    errorCode: details?.errorCode,
  });
  instance.waiters.splice(0).forEach((wake) => wake());
}

async function close(instance) {
  const { sdk, domain } = instance;
  for (const [event, handler] of instance.handlers) instance.client.removeHandler(event, handler);
  // binding another provider to the domain makes the SDK close this one
  await sdk.OpenFeature.setProviderAndWait(domain, new sdk.InMemoryProvider({}));
  instance.waiters.splice(0).forEach((wake) => wake());
}

/** @param {ClientConfig} config */
async function create(id, config) {
  check(config, { kind: 'string', relayUrl: 'string', 'apiKey?': 'string', 'context?': 'object', 'options?': 'object' });
  const kind = Object.hasOwn(KINDS, config.kind) ? KINDS[config.kind] : null;
  if (!kind) throw bad(`unknown kind ${config.kind}`);
  const options = config.options || {};
  check(options, Object.fromEntries(kind.options.map((name) => [`${name}?`, OPTION_TYPES[name]])), 'options');
  if (config.context && !kind.web) throw bad(`kind ${config.kind} has no static context`);

  const old = clients.get(id);
  if (old) {
    clients.delete(id);
    await close(old);
  }
  const sdk = kind.web ? webSdk : serverSdk;
  const instance = { sdk, web: !!kind.web, domain: `${id}#${++instances}`, events: [], waiters: [], handlers: [] };
  try {
    if (kind.web) await sdk.OpenFeature.setContext(instance.domain, config.context || {});
    await sdk.OpenFeature.setProviderAndWait(instance.domain, kind.create(config, options));
  } catch (err) {
    // the failed provider must not go on polling
    await sdk.OpenFeature.setProviderAndWait(instance.domain, new sdk.InMemoryProvider({}));
    throw new HttpError(422, err.code || 'GENERAL', err.message, err.constructor?.name || err.name);
  }
  instance.client = sdk.OpenFeature.getClient(instance.domain);
  for (const [event, type] of [
    [sdk.ProviderEvents.Ready, 'ready'],
    [sdk.ProviderEvents.ConfigurationChanged, 'configurationChanged'],
    [sdk.ProviderEvents.Error, 'error'],
    [sdk.ProviderEvents.Stale, 'stale'],
  ]) {
    const handler = (details) => record(instance, type, details);
    instance.client.addHandler(event, handler);
    instance.handlers.push([event, handler]);
  }
  clients.set(id, instance);
  return { id, ready: true };
}

const METHODS = {
  boolean: 'getBooleanDetails',
  string: 'getStringDetails',
  integer: 'getNumberDetails',
  float: 'getNumberDetails',
  object: 'getObjectDetails',
};

/** @param {Evaluation} body */
async function evaluate(instance, body) {
  check(body, { flagKey: 'string', type: 'string', default: 'any', 'context?': 'object' });
  const method = Object.hasOwn(METHODS, body.type) ? METHODS[body.type] : null;
  if (!method) throw bad(`unknown type ${body.type}`);
  if (instance.web && body.context) throw bad('a web SDK evaluates with its static context');
  const details = instance.web
    ? instance.client[method](body.flagKey, body.default)
    : await instance.client[method](body.flagKey, body.default, body.context || {});
  const { value, variant, reason, errorCode, errorMessage, flagMetadata } = details;
  return { value, variant, reason, errorCode, errorMessage, flagMetadata };
}

async function changeContext(instance, body) {
  if (!instance.web) throw bad('only a web SDK has a static context');
  check(body, { context: 'object' });
  const seen = instance.events.length;
  await instance.sdk.OpenFeature.setContext(instance.domain, body.context);
  const failed = instance.events.slice(seen).find((event) => event.type === 'error');
  if (failed) throw new HttpError(422, failed.errorCode || 'GENERAL', failed.message || '', 'ProviderError');
  return {};
}

async function events(instance, query) {
  const after = Number(query.get('after') || 0);
  const waitMs = Math.min(Number(query.get('waitMs') || 0), 60000);
  if (!Number.isInteger(after) || after < 0 || !(waitMs >= 0)) throw bad('after and waitMs must be numbers >= 0');
  if (instance.events.length <= after && waitMs > 0) {
    await new Promise((resolve) => {
      const timer = setTimeout(resolve, waitMs);
      instance.waiters.push(() => {
        clearTimeout(timer);
        resolve();
      });
    });
  }
  return { events: instance.events.slice(after), last: instance.events.length };
}

async function readBody(req) {
  const chunks = [];
  for await (const chunk of req) chunks.push(chunk);
  try {
    return JSON.parse(Buffer.concat(chunks).toString('utf8'));
  } catch (err) {
    throw bad(`the body is not JSON: ${err.message}`);
  }
}

async function route(req) {
  const url = new URL(req.url, 'http://driver');
  if (req.method === 'GET' && url.pathname === '/v1/health') return [200, HEALTH];
  const match = /^\/v1\/clients\/([^/]+)(\/evaluate|\/context|\/events)?$/.exec(url.pathname);
  if (!match) throw new HttpError(404, 'NOT_FOUND', 'no such path');
  const [, id, action] = match;
  const route = `${req.method} ${action || ''}`;
  if (route === 'PUT ') return [200, await create(id, await readBody(req))];
  const instance = clients.get(id);
  if (!instance) throw new HttpError(404, 'NOT_FOUND', `no client ${id}`);
  switch (route) {
    case 'DELETE ':
      clients.delete(id);
      await close(instance);
      return [204];
    case 'POST /evaluate':
      return [200, await evaluate(instance, await readBody(req))];
    case 'PUT /context':
      return [200, await changeContext(instance, await readBody(req))];
    case 'GET /events':
      return [200, await events(instance, url.searchParams)];
    default:
      throw new HttpError(404, 'NOT_FOUND', 'no such operation');
  }
}

http
  .createServer(async (req, res) => {
    let status;
    let body;
    try {
      [status, body] = await route(req);
    } catch (err) {
      status = err.status || 500;
      body = { error: { code: err.code || 'INTERNAL', message: err.message, class: err.errorClass } };
    }
    if (body === undefined) return res.writeHead(status).end();
    res.writeHead(status, { 'Content-Type': 'application/json' }).end(JSON.stringify(body));
  })
  .listen(Number(process.env.PORT || 8080));

process.on('SIGTERM', () => process.exit(0));
