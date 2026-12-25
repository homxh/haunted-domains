'use strict';

const assert = require('node:assert/strict');
const { spawnSync } = require('node:child_process');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { test } = require('node:test');

function run(args, overrides = {}) {
  const env = { ...process.env };
  delete env.PW_MODULE;
  delete env.CHROMIUM_PATH;
  const result = spawnSync(process.execPath, [path.join(__dirname, 'check.js'), ...args], {
    env: { ...env, ...overrides },
    encoding: 'utf8',
    timeout: 10000,
  });
  assert.ifError(result.error);
  assert.equal(result.status, 2, result.stderr);
  return result.stderr;
}

test('missing, empty and malformed --only selections fail before browser launch', () => {
  for (const args of [['--only'], ['--only', ''], ['--only', 'search,unknown']]) {
    const error = run(args, { CHROMIUM_PATH: '/missing/chromium' });
    assert.match(error, /Use --list/, JSON.stringify(args));
    assert.doesNotMatch(error, /Could not start Chromium/);
  }
});

test('empty and unresolved PW_MODULE fall back to installed Playwright', () => {
  const missing = path.join(__dirname, 'missing-chromium');
  for (const modulePath of ['', './missing-playwright.cjs']) {
    const error = run(['--only', 'index'], { PW_MODULE: modulePath, CHROMIUM_PATH: missing });
    assert.match(error, /Could not start Chromium/);
    assert.ok(error.includes(missing), error);
  }
});

test('custom PW_MODULE receives the default or overridden Chromium path', (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'pwcheck-'));
  t.after(() => fs.rmSync(dir, { recursive: true }));
  const modulePath = path.join(dir, 'playwright.cjs');
  fs.writeFileSync(modulePath, `
    exports.chromium = {
      async launch({ executablePath }) {
        throw new Error('received path: ' + executablePath);
      }
    };
  `);
  for (const overrides of [{}, { CHROMIUM_PATH: '' }, { CHROMIUM_PATH: '/custom/chrome' }]) {
    const error = run(['--only', 'index'], { PW_MODULE: modulePath, ...overrides });
    const expected = overrides.CHROMIUM_PATH || undefined;
    assert.ok(error.includes('received path: ' + expected), error);
  }
});
