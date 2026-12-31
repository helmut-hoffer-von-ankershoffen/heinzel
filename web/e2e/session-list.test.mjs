import assert from "node:assert/strict";
import { test } from "vitest";
import { sessionFailure } from "./session-list.mjs";

test("session diagnostics never print a private error, response body or transport exception", async () => {
  const refusal = (error) => sessionFailure({ text: async () => JSON.stringify({ error }) });
  assert.equal(await refusal("The session root cannot be opened safely; private details"), "session root");
  assert.equal(await refusal("private details"), "other refusal");
  assert.equal(await sessionFailure({ text: async () => "private details" }), "non-JSON");
  assert.equal(await sessionFailure({ text: () => Promise.reject(new Error("private details")) }), "unavailable");
});

test("the HTTP parser is distinct from a session storage failure", async () => {
  const protocol = { text: async () => "Invalid HTTP request received." };
  const index = { text: async () => JSON.stringify({ error: "The session index changed while it was being opened" }) };
  assert.equal(await sessionFailure(protocol), "HTTP protocol");
  assert.equal(await sessionFailure(index), "session index");
});
