'use strict';

// What the suite needs from its environment (see the contract in the README of the repository): the relay, and the
// scenarios of SCENARIOS_DIR.

const fs = require('node:fs');
const path = require('node:path');

const SCENARIOS_DIR = process.env.SCENARIOS_DIR || '/scenarios';
const API_KEY = process.env.RELAY_API_KEY;

const readJSON = (name) => JSON.parse(fs.readFileSync(path.join(SCENARIOS_DIR, name), 'utf8'));

// startFixtureRelay is the relay under test, which the caller runs.
const startFixtureRelay = async () => ({ url: process.env.RELAY_URL.replace(/\/+$/, ''), stop: async () => {} });

// The fields of the files. A runner refuses a field or a step it does not know, so a new one cannot be skipped
// without anybody noticing.
const SCENARIO_FIELDS = [
  'name', 'flag', 'context', 'status', 'body', 'bulk', 'absent', 'metadata', 'absentMetadata', 'source', 'basis',
];
function assertKnown(object, allowed, where) {
  const unknown = Object.keys(object).filter((field) => !allowed.includes(field));
  if (unknown.length > 0) {
    throw new Error(`${where}: unknown field ${unknown.join(', ')}`);
  }
}

// checkedScenarios is the list of scenarios of the file, with every field known.
function checkedScenarios() {
  const { scenarios } = readJSON('scenarios.json');
  scenarios.forEach((scenario) => assertKnown(scenario, SCENARIO_FIELDS, `scenario ${scenario.name}`));
  return scenarios;
}

// expectedDetails maps the wire answer of a scenario to what the OpenFeature SDK surfaces for a typed evaluation:
// an error answer gives the default value, reason ERROR and the error code; an answer with no value (a disabled
// flag) gives the default value with the reason of the answer; otherwise the answer itself.
function expectedDetails(scenario, defaultValue) {
  const { body } = scenario;
  if (body.errorCode) {
    return { value: defaultValue, variant: undefined, reason: 'ERROR', errorCode: body.errorCode };
  }
  if (!('value' in body)) {
    return { value: defaultValue, variant: body.variant, reason: body.reason };
  }
  return { value: body.value, variant: body.variant, reason: body.reason };
}

const TYPE_SUFFIXES = ['boolean', 'string', 'integer', 'float', 'object', 'array'];

// scenarioType is the type the scenario is evaluated as: the type of its value, or the type named by its flag key.
function scenarioType(scenario) {
  const { value } = scenario.body;
  if (typeof value === 'boolean' || typeof value === 'string') {
    return typeof value;
  }
  if (typeof value === 'number') {
    return 'number';
  }
  if (value !== undefined) {
    return 'object';
  }
  const suffix = scenario.flag.split('_').pop();
  if (suffix === 'string') {
    return 'string';
  }
  return TYPE_SUFFIXES.includes(suffix) && suffix !== 'boolean' ? 'object' : 'boolean';
}

// defaultFor is a default value that differs from what the scenario expects, so a value that came from the
// default instead of from the relay fails the assertion.
function defaultFor(type, scenario) {
  switch (type) {
    case 'boolean':
      return scenario.body.value === true ? false : scenario.body.value === false ? true : false;
    case 'string':
      return 'the-default';
    case 'number':
      return -1;
    default:
      return { default: true };
  }
}


// waitUntil runs check until it returns without throwing: what it waits for is a poll of the provider.
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
async function waitUntil(check, timeoutMs = 15000) {
  const deadline = Date.now() + timeoutMs;
  for (;;) {
    try {
      return await check();
    } catch (err) {
      if (err.fatal || Date.now() > deadline) {
        throw err;
      }
    }
    await sleep(50);
  }
}

const SEQUENCE_FIELDS = ['name', 'source', 'basis', 'relays', 'store', 'steps'];
const STEP_FIELDS = {
  publish: ['do', 'store'],
  request: ['do', 'relay', 'key', 'context', 'single', 'ifNoneMatch', 'query', 'save', 'eventually', 'expect'],
  connect: ['do', 'relay', 'key', 'stream'],
  event: ['do', 'stream', 'save'],
};
const EXPECT_FIELDS = [
  'status', 'etag', 'emptyBody', 'values', 'absent', 'noValue', 'reasons', 'errorCode', 'eventStreams', 'metadata',
  'flagMetadata',
];

// checkedSequences is the content of sequences.json, with every sequence, step and expectation field known.
function checkedSequences() {
  const file = readJSON('sequences.json');
  file.sequences.forEach((seq) => {
    assertKnown(seq, SEQUENCE_FIELDS, `sequence ${seq.name}`);
    seq.steps.forEach((step, idx) => {
      const where = `sequence ${seq.name}, step ${idx}`;
      if (!STEP_FIELDS[step.do]) {
        throw new Error(`${where}: unknown step ${step.do}`);
      }
      assertKnown(step, STEP_FIELDS[step.do], where);
      assertKnown(step.expect || {}, EXPECT_FIELDS, `${where}, expect`);
    });
  });
  return file;
}

module.exports = {
  API_KEY,
  checkedScenarios,
  checkedSequences,
  defaultFor,
  expectedDetails,
  scenarioType,
  startFixtureRelay,
  waitUntil,
};
