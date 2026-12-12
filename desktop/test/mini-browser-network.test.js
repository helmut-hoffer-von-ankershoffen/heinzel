import assert from "node:assert/strict";
import { connect } from "node:net";
import test from "node:test";
import { lookup as systemLookup } from "node:dns/promises";
import { connectHost, createGuestNetwork, publicAddress, resolvePublic, selectPublicAddress } from "../src/mini-browser-network.js";

test("broker excludes special, local, mapped and transition addresses", () => {
  for (const address of ["127.0.0.1", "10.1.2.3", "169.254.169.254", "100.64.0.1", "192.168.1.1", "224.0.0.1", "0.0.0.0", "198.18.0.1", "::1", "::ffff:8.8.8.8", "64:ff9b::808:808", "2002:808:808::1", "2001:db8::1", "fc00::1", "fe80::1%en0", "nonsense"]) assert.equal(publicAddress(address), false, address);
  for (const address of ["8.8.8.8", "1.1.1.1", "2606:4700:4700::1111"]) assert.equal(publicAddress(address), true, address);
});
test("DNS answers in every non-public class refuse, so a public name cannot point at this host or the tailnet", () => {
  const classes = {
    loopback: ["127.0.0.1", "127.255.0.1", "::1"],
    private: ["10.0.0.1", "172.16.0.1", "172.31.255.255", "192.168.0.1", "fc00::1", "fd12:3456::1"],
    linkLocal: ["169.254.0.1", "fe80::1"],
    tailnet: ["100.64.0.1", "100.100.100.100", "100.127.255.255", "fd7a:115c:a1e0::1"],
    unspecified: ["0.0.0.0", "::"],
  };
  for (const [name, addresses] of Object.entries(classes))
    for (const address of addresses) {
      assert.equal(publicAddress(address), false, `${name}: ${address}`);
      assert.throws(() => selectPublicAddress(["93.184.215.14", address]), undefined, `${name}: ${address}`);
    }
  for (const authority of ["mini.tail1234.ts.net:443", "printer.home.arpa:443", "nas.lan:443", "wiki.corp:443", "portal.intranet:443"]) assert.throws(() => connectHost(authority));
});
test("CONNECT accepts only canonical DNS authorities on TLS port", () => {
  assert.equal(connectHost("EXAMPLE.com:443"), "example.com");
  for (const authority of ["example.com:80", "example.com:8443", "127.0.0.1:443", "[::1]:443", "localhost:443", "host.local:443", "user@example.com:443", "example.com.:443", "example.com:443/path", "example.com:443\r\n", "example.com"]) assert.throws(() => connectHost(authority));
});
test("fresh session uses fixed proxy without bypass; credentials expire when broker closes", async () => {
  const network = await createGuestNetwork();
  let configuration, closed = false;
  await network.configure({ setProxy: async (value) => { configuration = value; }, closeAllConnections: async () => { closed = true; } });
  assert(closed);
  assert.equal(configuration.mode, "fixed_servers");
  assert.equal(configuration.proxyBypassRules, "<-loopback>");
  const proxy = new URL(configuration.proxyRules);
  assert.equal(proxy.hostname, "127.0.0.1");
  let credentials;
  network.authenticate({ isProxy: true, host: proxy.hostname, port: Number(proxy.port) }, (...args) => { credentials = args; });
  assert.equal(credentials[0], "guest");
  assert.equal(credentials[1].length, 64);
  for (const info of [{ isProxy: false, host: proxy.hostname, port: Number(proxy.port) }, { isProxy: true, host: "example.com", port: Number(proxy.port) }]) network.authenticate(info, (...args) => assert.deepEqual(args, []));
  const request = (headers) => new Promise((resolve, reject) => {
    const socket = connect({ host: proxy.hostname, port: Number(proxy.port) });
    let response = "";
    socket.setTimeout(2000, () => { socket.destroy(); reject(new Error("Probe timed out")); });
    socket.on("error", reject);
    socket.on("data", (data) => { response += data.toString(); });
    socket.on("end", () => resolve(response));
    socket.on("connect", () => socket.end(`CONNECT 127.0.0.1:443 HTTP/1.1\r\nHost: 127.0.0.1:443\r\n${headers}\r\n`));
  });
  try {
    assert.match(await request(""), /^HTTP\/1.1 407/);
    assert.equal(await request(`Proxy-Authorization: Basic ${Buffer.from(credentials.join(":" )).toString("base64")}\r\n`), "");
  } finally { network.close(); }
  network.authenticate({ isProxy: true, host: proxy.hostname, port: Number(proxy.port) }, (...args) => assert.deepEqual(args, []));
  await assert.rejects(network.configure({ setProxy: async () => {}, closeAllConnections: async () => {} }));
});

test("one private DNS answer refuses the entire destination, including rebinding answers", () => {
  assert.equal(selectPublicAddress(["1.1.1.1", "1.1.1.1"]), "1.1.1.1");
  for (const answers of [[], ["1.1.1.1", "127.0.0.1"], ["2606:4700:4700::1111", "::1"], ["not-an-address"]]) assert.throws(() => selectPublicAddress(answers));
});

test("names resolve through the system resolver (getaddrinfo), asking for every address", async () => {
  const asked = [];
  const lookup = async (host, options) => { asked.push([host, options]); return [{ address: "2606:4700:4700::1111", family: 6 }, { address: "1.1.1.1", family: 4 }]; };
  assert.equal(await resolvePublic("one.example.com", lookup), "2606:4700:4700::1111");
  assert.deepEqual(asked, [["one.example.com", { all: true, verbatim: true }]]);
});
test("the system's own answer is only a candidate: one non-public address, an empty or odd answer all refuse", async () => {
  const answer = (rows) => async () => rows;
  for (const rows of [[{ address: "8.8.8.8" }, { address: "10.0.0.5" }], [{ address: "127.0.0.1" }], [{ address: "fe80::1%en0" }], [], null, [{}]])
    await assert.rejects(resolvePublic("x.example.com", answer(rows)), /Unsupported browser destination/, JSON.stringify(rows));
  await assert.rejects(resolvePublic("x.example.com", async () => { throw Object.assign(new Error("nope"), { code: "ENOTFOUND" }); }), /nope/);
});
test("a lookup that never answers fails after the deadline instead of hanging the tunnel", async () => {
  await assert.rejects(resolvePublic("slow.example.com", () => new Promise(() => {}), 20), /timed out/);
});
test("the system resolver honours /etc/hosts (c-ares did not): localhost resolves, then address admission refuses it", async () => {
  const rows = await systemLookup("localhost", { all: true });
  assert.ok(rows.some((row) => row.address === "127.0.0.1" || row.address === "::1"));
  await assert.rejects(resolvePublic("localhost"), /Unsupported browser destination/);
});
test("the broker resolves with the injected system lookup, and a private answer closes the tunnel without connecting", async () => {
  const asked = [];
  const network = await createGuestNetwork({ lookup: async (host, options) => { asked.push([host, options]); return [{ address: "127.0.0.1", family: 4 }]; } });
  let proxy, credentials;
  await network.configure({ setProxy: async (value) => { proxy = new URL(value.proxyRules); }, closeAllConnections: async () => {} });
  network.authenticate({ isProxy: true, host: "127.0.0.1", port: Number(proxy.port) }, (...args) => { credentials = args; });
  try {
    const answer = await new Promise((resolve, reject) => {
      const socket = connect({ host: "127.0.0.1", port: Number(proxy.port) });
      let text = "";
      socket.setTimeout(3000, () => { socket.destroy(); reject(new Error("Probe timed out")); });
      socket.on("error", reject);
      socket.on("data", (data) => { text += data.toString(); });
      socket.on("close", () => resolve(text));
      socket.on("connect", () => socket.write(`CONNECT split.example.com:443 HTTP/1.1\r\nHost: split.example.com:443\r\nProxy-Authorization: Basic ${Buffer.from(credentials.join(":")).toString("base64")}\r\n\r\n`));
    });
    assert.equal(answer, "");
    assert.deepEqual(asked, [["split.example.com", { all: true, verbatim: true }]]);
  } finally { network.close(); }
});
