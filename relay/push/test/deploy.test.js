// deploy.sh sets the three APNs secrets from the owner's key directory without ever printing a value.
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { chmodSync, mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

const script = fileURLToPath(new URL("../deploy.sh", import.meta.url));

function setup(env) {
  const dir = mkdtempSync(join(tmpdir(), "relay-deploy-"));
  writeFileSync(join(dir, "apns.env"), env);
  const armour = (edge) => `-----${edge} ${"PRIVATE"} KEY-----`; // a stand-in .p8, not a key
  writeFileSync(join(dir, "AuthKey_KEYID12345.p8"), `${armour("BEGIN")}\nSECRETKEYBYTES\n${armour("END")}\n`);
  // A stand-in for wrangler: records each secret's name and the stdin it was given, and prints nothing.
  const stub = join(dir, "wrangler");
  writeFileSync(stub, `#!/bin/sh\ncat > "${dir}/got-$3"\n`);
  chmodSync(stub, 0o755);
  return { dir, run: () => spawnSync("bash", [script, "secrets"], { env: { ...process.env, APNS_DIR: dir, WRANGLER_CMD: stub }, encoding: "utf8" }) };
}

test("the secrets reach wrangler on stdin and never the terminal", () => {
  const { dir, run } = setup('APNS_KEY_ID=KEYID12345\nexport APNS_TEAM_ID="TEAMID6789"\nAPNS_TOPIC=team.heinzel.apple\n');
  const result = run();
  assert.equal(result.status, 0, result.stderr);
  assert.equal(readFileSync(join(dir, "got-APNS_KEY_ID"), "utf8"), "KEYID12345");
  assert.equal(readFileSync(join(dir, "got-APNS_TEAM_ID"), "utf8"), "TEAMID6789");
  assert.match(readFileSync(join(dir, "got-APNS_KEY"), "utf8"), /SECRETKEYBYTES/);
  for (const output of [result.stdout, result.stderr]) assert.doesNotMatch(output, /KEYID12345|TEAMID6789|SECRETKEYBYTES/);
});

test("a topic other than the Worker's is refused before anything is set", () => {
  const { dir, run } = setup("APNS_KEY_ID=KEYID12345\nAPNS_TEAM_ID=TEAMID6789\nAPNS_TOPIC=other.app\n");
  const result = run();
  assert.notEqual(result.status, 0);
  assert.throws(() => readFileSync(join(dir, "got-APNS_KEY_ID")));
  assert.doesNotMatch(result.stderr, /KEYID12345|TEAMID6789/);
});
