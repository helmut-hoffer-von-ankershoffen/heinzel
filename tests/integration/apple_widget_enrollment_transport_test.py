"""Exercise the actual bounded WebKit script with fictional paired credentials."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from heinzel.testing import process_hang

pytestmark = pytest.mark.integration
ROOT = Path(__file__).resolve().parents[2]


def test_enrollment_script_restricts_credentials_origin_and_response_size():
    node = shutil.which("node")
    if not node:
        pytest.skip("Node is required to exercise the WebKit script")
    source = (ROOT / "apple/Shared/WidgetEnrollmentTransport.swift").read_text(encoding="utf-8")
    script = source.split('static let script = """', 1)[1].split('        """', 1)[0]
    harness = """
const assert = require('node:assert/strict');
const {webcrypto, createHash} = require('node:crypto');
globalThis.crypto = webcrypto;
const AsyncFunction = Object.getPrototypeOf(async function(){}).constructor;
const origin = 'https://example.test';
const bearer = 'hzd_' + 'x'.repeat(43);
const fingerprint = createHash('sha256').update('heinzel-widget-pair-v1|' + origin + '|' + bearer).digest('hex');
const script = new AsyncFunction('origin','operation','payload','expectedFingerprint','installation', SCRIPT);
const run = (origin, operation, payload) => script(origin, operation, payload, fingerprint);
globalThis.location = {origin};
globalThis.localStorage = {getItem: key => key === 'hz.device' ? bearer : null};
const epoch = 'a'.repeat(32), revision = 'b'.repeat(32), workspace = 'c'.repeat(64), attempt = 'd'.repeat(32);
const negotiated = {epoch, revision, workspace_id:workspace, last_attempt:null};
const receipt = {epoch, revision, workspace_id:workspace, attempt,
                 operation:'issue', expires_at:'2026-11-16T04:00:00Z'};
let status = 200, mime = 'application/json', calls = [];
let chunks = [Buffer.from(JSON.stringify({...negotiated, leaked:bearer}))];
let switchOrigin = false, switchPair = false, cancelled = false;
globalThis.fetch = async (url, opts) => {
  calls.push({url, opts});
  if (switchPair) globalThis.localStorage = {getItem: () => 'hzd_' + 'y'.repeat(43)};
  return {status, headers: {get: () => mime}, body: {getReader: () => {
    let index = 0;
    return {read: async () => {
      if (switchOrigin) globalThis.location.origin = 'https://other.test';
      return index < chunks.length ? {done:false, value:chunks[index++]} : {done:true};
    }, cancel: async () => { cancelled = true; }};
  }}};
};
(async () => {
  let result = await run(origin, 'negotiate', '');
  assert.deepEqual(result, {state:'ok', body:JSON.stringify(negotiated)});
  assert.equal(calls[0].url, '/api/_web/widget-fence');
  assert.equal(calls[0].opts.headers.Authorization, 'Bearer ' + bearer);
  assert.equal(calls[0].opts.credentials, 'omit');
  assert.equal(calls[0].opts.mode, 'same-origin');
  assert(!('X-Hz-Widget-Installation' in calls[0].opts.headers));
  assert.equal(calls[0].opts.redirect, 'error');
  assert.equal(calls[0].opts.cache, 'no-store');
  assert(!JSON.stringify(result).includes(bearer));
  const payload = '{"operation":"issue","commitment":"' + 'a'.repeat(64) + '"}';
  chunks = [Buffer.from(JSON.stringify({...receipt, leaked:bearer}))];
  result = await run(origin, 'mutate', payload);
  assert.deepEqual(result, {state:'ok', body:JSON.stringify(receipt)});
  assert(!JSON.stringify(result).includes(bearer));
  assert.equal(calls[1].url, '/api/_web/widget-fenced-credential');
  assert.equal(calls[1].opts.body, payload);
  assert(!calls[1].opts.body.includes(bearer));
  const revokePayload = '{"operation":"revoke","commitment":null}';
  const revokeReceipt = {...receipt, operation:'revoke', expires_at:null};
  chunks = [Buffer.from(JSON.stringify(revokeReceipt))];
  assert.deepEqual(await run(origin, 'mutate', revokePayload), {state:'ok', body:JSON.stringify(revokeReceipt)});
  chunks = [Buffer.from(JSON.stringify(receipt))];
  assert.equal((await run(origin, 'mutate', revokePayload)).state, 'unavailable');
  chunks = [Buffer.from(JSON.stringify({...revokeReceipt, expires_at:'2026-11-16T04:00:00Z'}))];
  assert.equal((await run(origin, 'mutate', revokePayload)).state, 'unavailable');
  const missingExpiry = {...revokeReceipt}; delete missingExpiry.expires_at;
  chunks = [Buffer.from(JSON.stringify(missingExpiry))];
  assert.equal((await run(origin, 'mutate', revokePayload)).state, 'unavailable');
  chunks = [Buffer.from(JSON.stringify(revokeReceipt))];
  assert.equal((await run(origin, 'mutate', payload)).state, 'unavailable');
  chunks = [Buffer.from(JSON.stringify({...negotiated, last_attempt:'not-hex'}))];
  assert.equal((await run(origin, 'negotiate', '')).state, 'unavailable');
  chunks = [Buffer.alloc(2048, 65), Buffer.alloc(2049, 65)];
  result = await run(origin, 'mutate', payload);
  assert.equal(result.state, 'unavailable'); assert(cancelled);
  chunks = [Buffer.from('{}')]; mime = 'text/html';
  assert.equal((await run(origin, 'negotiate', '')).state, 'unavailable');
  mime = 'application/json'; status = 409;
  assert.equal((await run(origin, 'mutate', payload)).state, 'conflict');
  status = 404;
  assert.equal((await run(origin, 'negotiate', '')).state, 'unsupported');
  assert.equal((await run(origin, 'mutate', payload)).state, 'unavailable');
  status = 500;
  assert.equal((await run(origin, 'negotiate', '')).state, 'unavailable');
  status = 401;
  assert.equal((await run(origin, 'negotiate', '')).state, 'unauthorized');
  const workingFetch = globalThis.fetch;
  globalThis.fetch = async () => { throw new Error('offline'); };
  assert.equal((await run(origin, 'negotiate', '')).state, 'unavailable');
  globalThis.fetch = workingFetch;
  status = 403;
  assert.equal((await run(origin, 'mutate', payload)).state, 'unauthorized');
  status = 200; switchOrigin = true;
  assert.equal((await run(origin, 'mutate', payload)).state, 'unavailable');
  globalThis.location.origin = origin; switchOrigin = false;
  globalThis.localStorage = {getItem: () => 'session-token'};
  const count = calls.length;
  assert.equal((await run(origin, 'mutate', payload)).state, 'unauthorized');
  assert.equal(calls.length, count);
  globalThis.localStorage = {getItem: () => 'hzd_' + 'y'.repeat(43)};
  assert.equal((await run(origin, 'mutate', payload)).state, 'unavailable');
  assert.equal(calls.length, count);
  let reads = 0;
  globalThis.localStorage = {getItem: () => ++reads === 1 ? bearer : 'hzd_' + 'y'.repeat(43)};
  assert.equal((await run(origin, 'mutate', payload)).state, 'unavailable');
  assert.equal(calls.length, count);
  globalThis.localStorage = {getItem: () => bearer}; switchPair = true;
  assert.equal((await run(origin, 'mutate', payload)).state, 'unavailable');
  assert.equal(calls.length, count + 1);
  globalThis.localStorage = {getItem: () => bearer}; status = 404;
  assert.equal((await run(origin, 'negotiate', '')).state, 'unavailable');
  // Two installations, one shared iCloud sign-in. Only digests go back to the app.
  switchPair = false; status = 200;
  const phone = '1'.repeat(32), tablet = '2'.repeat(32);
  let paired = null, shared = bearer;
  globalThis.localStorage = {getItem: key => key === 'hz.device' ? paired : null};
  globalThis.sessionStorage = {getItem: key => key === 'hz.token' ? shared : null};
  const identity = installation => script(origin, 'fingerprint', '', '', installation);
  const cloud = (pair, installation, body = '') =>
      script(origin, body ? 'mutate' : 'negotiate', body, pair.authorization, installation);
  const a = await identity(phone), b = await identity(tablet);
  assert.match(a.journal, /^[a-f0-9]{64}$/);
  assert.match(a.authorization, /^[a-f0-9]{64}$/);
  assert.notEqual(a.journal, b.journal);
  assert.notEqual(a.authorization, b.authorization);
  assert.notEqual(a.journal, fingerprint);
  assert(!JSON.stringify(a).includes(bearer));
  chunks = [Buffer.from(JSON.stringify({...negotiated, leaked:bearer, installation:phone}))];
  const initial = calls.length;
  for (const bad of ['', null, 'A'.repeat(32), 'a'.repeat(31), 'x'.repeat(32), tablet]) {
    assert.equal((await cloud(a, bad)).state, 'unavailable');
  }
  for (const bad of [null, '', 'not-a-device', 'hzw_' + 's'.repeat(43)]) {
    shared = bad;
    assert.equal((await cloud(a, phone)).state, 'unauthorized');
  }
  shared = bearer;
  paired = bearer;
  assert.deepEqual(await identity(phone), {journal:fingerprint, authorization:fingerprint});
  assert.equal((await cloud(a, phone)).state, 'unavailable');
  paired = null;
  assert.equal(calls.length, initial);
  assert.deepEqual(await cloud(a, phone), {state:'ok', body:JSON.stringify(negotiated)});
  assert.equal(calls.at(-1).url, '/api/_web/widget-cloud-fence');
  assert.equal(calls.at(-1).opts.headers['X-Hz-Widget-Installation'], phone);
  assert.equal(calls.at(-1).opts.headers.Authorization, 'Bearer ' + shared);
  assert.equal(calls.at(-1).opts.body, undefined);
  assert.equal(calls.at(-1).opts.redirect, 'error');
  assert.equal(calls.at(-1).opts.credentials, 'omit');
  chunks = [Buffer.from(JSON.stringify(receipt))];
  assert.deepEqual(await cloud(b, tablet, payload), {state:'ok', body:JSON.stringify(receipt)});
  assert.equal(calls.at(-1).url, '/api/_web/widget-cloud-fenced-credential');
  assert.equal(calls.at(-1).opts.headers['X-Hz-Widget-Installation'], tablet);
  assert.equal(calls.at(-1).opts.body, payload);
  chunks = [Buffer.from(JSON.stringify(revokeReceipt))];
  assert.deepEqual(await cloud(a, phone, revokePayload), {state:'ok', body:JSON.stringify(revokeReceipt)});
  assert.equal(calls.at(-1).opts.headers['X-Hz-Widget-Installation'], phone);
  assert.equal(calls.at(-1).opts.body, revokePayload);
  status = 404;
  assert.equal((await cloud(a, phone)).state, 'unsupported');
  status = 200;
  const fresh = 'hzd_' + 'z'.repeat(43);
  shared = fresh;
  const rotated = await identity(phone);
  assert.equal(a.journal, rotated.journal);
  assert.notEqual(a.authorization, rotated.authorization);
  const after = calls.length;
  assert.equal((await cloud(a, phone)).state, 'unavailable');
  assert.equal(calls.length, after);
  assert.equal((await cloud(rotated, phone, revokePayload)).state, 'ok');
  assert.equal(calls.at(-1).opts.headers.Authorization, 'Bearer ' + fresh);
  // A changed source, sign-out or rotation during the request or the response must win.
  for (const change of [() => {paired = fresh}, () => {shared = null}, () => {shared = bearer}]) {
    for (const at of ['fetch','read']) {
      shared = fresh; paired = null;
      globalThis.fetch = async (...args) => {
        const response = await workingFetch(...args);
        if (at === 'fetch') change();
        const reader = response.body.getReader();
        response.body.getReader = () => ({cancel: reader.cancel, read: async () => {
          change(); return reader.read();
        }});
        return response;
      };
      assert.equal((await cloud(rotated, phone, revokePayload)).state, 'unavailable');
    }
  }
})().catch(error => { console.error(error); process.exit(1); });
""".replace("SCRIPT", json.dumps(script))
    subprocess.run([node, "-e", harness], check=True, timeout=process_hang())
