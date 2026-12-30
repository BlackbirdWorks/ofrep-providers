'use strict';

// The official OFREP web provider (@openfeature/ofrep-web-provider) with the OpenFeature web SDK, run in Node against
// a relay that serves the scenario flags: every scenario of scenarios.json, one evaluation context each, in bulk.

const { afterAll, beforeAll, describe, expect, test } = require('@jest/globals');
const { OFREPWebProvider } = require('@openfeature/ofrep-web-provider');
const { OpenFeature } = require('@openfeature/web-sdk');

const {
  API_KEY, checkedScenarios, defaultFor, expectedDetails, scenarioType, startFixtureRelay,
} = require('./harness');

const DETAILS = {
  boolean: 'getBooleanDetails', string: 'getStringDetails', number: 'getNumberDetails', object: 'getObjectDetails',
};

describe('scenarios, one evaluation context each', () => {
  let relay;
  let client;
  const scenarios = checkedScenarios();
  let ran = 0;

  beforeAll(async () => {
    relay = await startFixtureRelay();
    const provider = new OFREPWebProvider({
      baseUrl: relay.url, headers: [['X-API-Key', API_KEY]], cacheMode: 'disabled',
    });
    await OpenFeature.setProviderAndWait(provider, { targetingKey: 'first' });
    client = OpenFeature.getClient();
  });

  afterAll(async () => {
    await OpenFeature.close();
    await relay.stop();
    // every scenario of the file ran
    expect(ran).toBe(scenarios.length);
  });

  test.each(scenarios.map((scenario) => [scenario.name, scenario]))('bulk: %s', async (_name, scenario) => {
    ran += 1;
    await OpenFeature.setContext(scenario.context);
    const type = scenarioType(scenario);
    const fallback = defaultFor(type, scenario);
    const got = client[DETAILS[type]](scenario.flag, fallback);
    const want = scenario.bulk === 'omitted'
      ? { value: fallback, variant: undefined, reason: 'ERROR', errorCode: 'FLAG_NOT_FOUND' }
      : expectedDetails(scenario, fallback);

    expect(got.flagKey).toBe(scenario.flag);
    expect(got.value).toEqual(want.value);
    expect(got.variant).toBe(want.variant);
    expect(got.reason).toBe(want.reason);
    expect(got.errorCode).toBe(want.errorCode);
    for (const [key, value] of Object.entries(scenario.metadata || {})) {
      expect(got.flagMetadata[key]).toEqual(value);
    }
    // as in the conformance suite, a scenario without metadata does not check it
    for (const key of scenario.metadata ? scenario.absentMetadata || [] : []) {
      expect(got.flagMetadata).not.toHaveProperty(key);
    }
  });
});
