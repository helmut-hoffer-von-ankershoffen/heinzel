// Real Core main and MCP protocol under a fictional hostile caller; no Electron or external provider.
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { OwnedMcpRuntime } from "../build/src/mcp-runtime.js";
import { openProfile } from "../build/src/profile.js";

const [root, executable] = process.argv.slice(2);
const profile = openProfile(join(root, "profiles"), { name: "fictional", channel: "development" });
// A stopped generation's profile is removed with its server: read the audits while it is still there.
let records = [];
const runtime = new OwnedMcpRuntime({
  profile,
  executable: () => executable,
  record: (running) => {
    if (running === null) records = audits(profile.directory);
  },
});
let ready, stopped;
try {
  ready = await runtime.start();
  assert.equal((await runtime.check()).readiness, "authenticated-initialized");
} finally {
  stopped = await runtime.stop();
  assert.equal(stopped.ownedServer, "closed");
}
function audits(folder) {
  return readdirSync(folder, { withFileTypes: true }).flatMap((entry) => {
    const path = join(folder, entry.name);
    if (entry.isDirectory()) return audits(path);
    return entry.name.startsWith(".fixture-audit-") ? [JSON.parse(readFileSync(path, "utf8"))] : [];
  });
}
assert(records.length >= 4);
assert.deepEqual(audits(profile.directory), [], "the stopped generation's profile is gone");
process.stdout.write(
  JSON.stringify({
    audits: records.length,
    private: records.every((record) => record.private && record.update_check === false),
    updates: records.reduce((total, record) => total + record.updates, 0),
    external: records.reduce((total, record) => total + record.external, 0),
    ready: ready.readiness === "authenticated-initialized",
    stopped: stopped.ownedServer === "closed",
  }),
);
