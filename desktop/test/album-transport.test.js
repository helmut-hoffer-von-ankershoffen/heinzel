import test from "node:test";
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { readFile } from "node:fs/promises";
import vm from "node:vm";
import { albums, firstAlbum as album, albumIntent, verified, remoteURL, filmResponse, filmURL, installWorkspaceFilm, createAlbumTransport } from "../src/album-transport.js";

test("catalog pins all 37 identities and the approved extended digest", () => {
  assert.equal(album.tracks.length, 37);
  assert.equal(new Set(album.tracks.map(t => t.id)).size, 37);
  assert.equal(album.tracks.find(t => t.id === "berlin-evening-extended").media.sha256,
    "306c4b7f00c9f89aa80b624f7dcaeace22c52a14ece3b3f7a1e9b107d6c0f126");
});
const [newest] = albums;
test("the newest album comes first and every track belongs to one album", () => {
  assert.deepEqual(albums.map(({ id, tracks }) => [id, tracks.length]),
    [["stay-close-until-we-see-the-light", 14], ["dreaming-of-electric-snow", 37]]);
  const ids = albums.flatMap(({ tracks }) => tracks.map(({ id }) => id));
  assert.equal(new Set(ids).size, ids.length);
  for (const { media, position } of newest.tracks) {
    assert.match(remoteURL(media), /\/media\/sha256\/[a-f0-9]{64}\.mp4$/);
    assert.equal(newest.tracks[position - 1].media, media);
  }
});
test("the page is told the albums this app can play", async () => {
  const preload = await readFile(new URL("../src/preload.cjs", import.meta.url), "utf8");
  assert.deepEqual(JSON.parse(/albums: Object\.freeze\((\[[^\]]*\])\)/.exec(preload)[1]), albums.map(({ id }) => id));
});
test("only catalog selection and narrow intents cross the boundary", () => {
  assert.equal(albumIntent("select", { trackID: album.tracks[0].id }), "select");
  for (const [action, options] of [["select", { trackID: "../bad" }], ["play", { url: "file:///etc/passwd" }],
    ["select", { trackID: album.tracks[0].id, url: "https://example.com" }], ["execute", {}], ["play", []],
    ["play", { albumID: "other" }], ["play", { albumID: undefined }], ["play", { trackID: album.tracks[0].id }],
    ["select", { albumID: album.id }], ["select", { albumID: newest.id, trackID: album.tracks[0].id }],
    ["next", { albumID: album.id }], ["toggle", { albumID: album.id }]])
    assert.throws(() => albumIntent(action, options), JSON.stringify([action, options]));
  assert.equal(albumIntent("play", { albumID: newest.id }), "play");
  assert.equal(albumIntent("select", { albumID: newest.id, trackID: newest.tracks[0].id }), "select");
});
test("cache verification requires both exact bytes and digest", () => {
  const bytes = Buffer.from("verified fixture");
  const media = { bytes: bytes.length, sha256: createHash("sha256").update(bytes).digest("hex") };
  assert.equal(verified(bytes, media), true);
  assert.equal(verified(Buffer.from("modified fixture"), media), false);
  assert.equal(verified(bytes, { ...media, bytes: 1 }), false);
});


test("remote objects must match their catalog digest exactly", () => {
  assert.equal(remoteURL(album.tracks[0].media), "https://latent-heinzels.heinzel.team" + album.tracks[0].media.key);
  assert.throws(() => remoteURL({ ...album.tracks[0].media, key: "/arbitrary.mp4" }));
});
test("film protocol rejects arbitrary paths and methods before filesystem access", async () => {
  const response = await filmResponse(new Request("heinzel-album://film/other.mp4"), "/missing");
  assert.equal(response.status, 404);
});
test("startup is idle and queued requests recheck renderer provenance", async () => {
  const transport = createAlbumTransport({
    app: { getPath: () => "/missing" },
    BrowserWindow: class { constructor() { throw new Error("Unexpected audio startup"); } },
    publish: () => {},
  });
  assert.equal(transport.snapshot().playing, false);
  assert.equal(transport.snapshot().positionSeconds, 0);
  await assert.rejects(transport.handle("play", {}, () => false), /document changed/);
  for (const action of ["download", "pauseDownload", "resumeDownload", "cancelDownload"])
    assert.equal(albumIntent(action), action);
});

function transportFixture(fetchObject = async () => { throw new Error("offline fixture"); }) {
  const calls = [], changes = [];
  let privateRequest, filterRequests;
  let windows = 0;
  const media = { currentTime: 0, duration: 92, paused: true, ended: false, volume: 1, muted: false,
    pause() { this.paused = true; }, load() { this.currentTime = 0; },
    async play() { this.paused = false; } };
  const context = vm.createContext({ document: { querySelector: () => media }, window: {} });
  const ready = readFile(new URL("../src/album-audio.js", import.meta.url), "utf8")
    .then(source => vm.runInContext(source, context));
  let audioWindow;
  class AudioWindow {
    constructor() { windows++; audioWindow = this; }
    isDestroyed() { return false; }
    loadFile() { return Promise.resolve(); }
    webContents = {
      session: {
        protocol: { handle(_scheme, handler) { privateRequest = handler; } },
        webRequest: { onBeforeRequest(handler) { filterRequests = handler; } },
      },
      id: 7, mainFrame: { url: new URL("../src/album-audio.html", import.meta.url).href },
      isDestroyed() { return false; }, getURL() { return this.mainFrame.url; },
      setWindowOpenHandler() {}, on() {},
      async executeJavaScript(script) {
        const [action] = JSON.parse("[" + script.slice(script.indexOf("(") + 1, -1) + "]");
        calls.push(action);
        await ready;
        return vm.runInContext(script, context);
      },
    };
  }
  const transport = createAlbumTransport({ BrowserWindow: AudioWindow,
    app: { getPath: () => "/missing-album-fixture" }, publish: state => changes.push(state),
    fetchObject,
  });
  return {
    transport, calls, changes, media, windows: () => windows,
    get frame() { return audioWindow.webContents.mainFrame; },
    get privateRequest() { return privateRequest; }, get filterRequests() { return filterRequests; },
    advance: value => { media.currentTime = value; } };
}
test("an isolated audio document accepts a referrerless catalog media request", async () => {
  const fixture = transportFixture();
  await fixture.transport.handle("play");
  const request = new Request(`heinzel-album://film/${album.tracks[0].media.sha256}.mp4`);
  // With no cache in this fixture, 404 shows the request reached catalog verification.
  assert.equal((await fixture.privateRequest(request)).status, 404);
  for (const details of [
    { webContentsId: 42, resourceType: "media", url: request.url },
    { webContentsId: 7, resourceType: "subFrame", url: request.url },
    { webContentsId: 7, resourceType: "xhr", url: request.url },
  ]) fixture.filterRequests(details, decision => assert.equal(decision.cancel, true));
  await fixture.transport.handle("pause");
});

test("real audio script reads gain through playing, silent, restored, paused and resumed transport", async () => {
  const f = transportFixture();
  await f.transport.handle("play");
  for (const gain of [.65, 0, .4]) {
    const state = await f.transport.handle("volume", { gain });
    assert.equal(f.media.volume, gain);
    assert.equal(state.gain, gain);
    assert.equal(state.playing, true);
  }
  f.advance(12);
  assert.equal((await f.transport.handle("pause")).playing, false);
  const resumed = await f.transport.handle("play");
  assert.equal(resumed.playing, true);
  assert.equal(resumed.positionSeconds, 12);
  assert.equal(resumed.gain, .4);
  assert.equal((await f.transport.handle("next")).gain, .4);
  f.media.muted = true;
  assert.equal((await f.transport.handle("status")).gain, 0);
  f.media.ended = true;
  assert.equal((await f.transport.handle("status")).playing, false);
  await f.transport.handle("pause");
});
test("volume rejects coercions, nonfinite, out of bounds and extra options", () => {
  for (const gain of [NaN, Infinity, -Infinity, -.1, 1.1, "0.4", null, undefined])
    assert.throws(() => albumIntent("volume", { gain }));
  for (const options of [{}, [], { gain: .4, trackID: album.tracks[0].id }])
    assert.throws(() => albumIntent("volume", options));
});
test("resolved play is not proof of playback and rejected play never claims success", async () => {
  const f = transportFixture();
  f.media.play = async () => {};
  assert.equal((await f.transport.handle("play")).playing, false);
  f.media.play = async () => { throw new Error("play refused"); };
  await assert.rejects(f.transport.handle("play"), /play refused/);
  assert.equal(f.transport.snapshot().playing, false);
});
test("passive reads preserve cover selection and never publish; cold pause creates no window", async () => {
  const f = transportFixture();
  const before = f.transport.snapshot();
  for (const action of ["status", "catalog", "status"]) assert.deepEqual(await f.transport.handle(action), before);
  assert.equal(before.media.selectedTrackID, null);
  assert.equal(f.changes.length, 0);
  await f.transport.handle("pausePlayback");
  assert.equal(f.windows(), 0);
});
test("resume and same-track reselection preserve position; selecting another playing track plays it", async () => {
  const f = transportFixture();
  await f.transport.handle("play");
  f.advance(42);
  await f.transport.handle("pause");
  assert.equal(f.transport.snapshot().positionSeconds, 42);
  await f.transport.handle("toggle");
  await f.transport.handle("select", { trackID: album.tracks[0].id });
  assert.equal(f.calls.filter(action => action === "source").length, 1);
  assert.equal(f.transport.snapshot().playing, true);
  await f.transport.handle("select", { trackID: album.tracks[1].id });
  assert.equal(f.calls.filter(action => action === "source").length, 2);
  assert.equal(f.calls.at(-1), "play");
  assert.equal(f.transport.snapshot().media.selectedTrackID, album.tracks[1].id);
  await f.transport.handle("pause");
});


test("picking an album plays it from its start, and a page that names none means the first album", async () => {
  const f = transportFixture();
  const picked = await f.transport.handle("play", { albumID: newest.id });
  assert.equal(picked.media.albumID, newest.id);
  assert.equal(picked.media.selectedTrackID, newest.tracks[0].id);
  assert.deepEqual(picked.media.tracks.map(({ id }) => id), newest.tracks.map(({ id }) => id));
  assert.equal(picked.total, 14);
  assert.equal(picked.totalBytes, newest.tracks.reduce((sum, { media }) => sum + media.bytes, 0));
  await f.transport.handle("next");
  f.advance(30);
  await f.transport.handle("pause");
  // The same album again goes on where it was; the other one starts at its first track.
  assert.equal((await f.transport.handle("play", { albumID: newest.id })).positionSeconds, 30);
  const other = await f.transport.handle("play");
  assert.equal(other.media.albumID, album.id);
  assert.equal(other.media.selectedTrackID, album.tracks[0].id);
  assert.equal(other.positionSeconds, 0);
  assert.equal(other.total, 37);
  await f.transport.handle("pause");
});
test("next and previous stay inside the album at both ends", async () => {
  const f = transportFixture();
  for (const each of albums) {
    await f.transport.handle("play", { albumID: each.id });
    const before = await f.transport.handle("previous");
    assert.equal(before.media.albumID, each.id);
    assert.equal(before.media.selectedTrackID, each.tracks.at(-1).id);
    const after = await f.transport.handle("next");
    assert.equal(after.media.albumID, each.id);
    assert.equal(after.media.selectedTrackID, each.tracks[0].id);
  }
  await f.transport.handle("pause");
});
test("a track names its album, and a refused source is loaded again before it plays", async () => {
  const f = transportFixture();
  const chosen = await f.transport.handle("select", { trackID: newest.tracks[2].id });
  assert.equal(chosen.media.albumID, newest.id);
  const load = f.media.load;
  f.media.load = () => { throw new Error("no source"); };
  await assert.rejects(f.transport.handle("play", { albumID: album.id }), /no source/);
  f.media.load = load;
  const sources = f.calls.filter(action => action === "source").length;
  assert.equal((await f.transport.handle("toggle")).media.albumID, album.id);
  assert.equal(f.calls.filter(action => action === "source").length, sources + 1);
  await f.transport.handle("pause");
});
test("each album keeps its own download: the other one neither stops nor shows it", async () => {
  const waiting = new Map();
  const f = transportFixture((url, { signal }) => new Promise((_resolve, reject) => {
    waiting.set(url, reject);
    signal.addEventListener("abort", () => reject(new Error("aborted")));
  }));
  await f.transport.handle("resumeDownload");
  assert.equal(f.transport.snapshot().phase, "downloading");
  const other = await f.transport.handle("play", { albumID: newest.id });
  assert.equal(other.phase, "downloading");
  while (waiting.size < 2) await new Promise(setImmediate); // the first album's own request is still open
  const paused = await f.transport.handle("pauseDownload");
  assert.equal(paused.phase, "paused");
  await f.transport.handle("pausePlayback");
  assert.equal((await f.transport.handle("play", { albumID: album.id })).phase, "downloading");
  await f.transport.handle("cancelDownload");
  await f.transport.handle("pause");
});
test("choosing another track while paused moves to it and starts it", async () => {
  const f = transportFixture();
  await f.transport.handle("play");
  f.advance(30);
  await f.transport.handle("pause");
  const chosen = await f.transport.handle("select", { trackID: album.tracks[1].id });
  assert.equal(chosen.media.selectedTrackID, album.tracks[1].id);
  assert.equal(chosen.positionSeconds, 0);
  assert.equal(chosen.playing, true);
  assert.equal(f.calls.at(-1), "play");
  await f.transport.handle("pause");
});

test("seek is bound to the loaded track and moves the actual album audio element", async () => {
  const f = transportFixture();
  const trackID = album.tracks[0].id;
  assert.equal((await f.transport.handle("seek", { trackID, seconds: 65 })).positionSeconds, 0);
  assert.equal(f.windows(), 0);
  await f.transport.handle("play");
  const sought = await f.transport.handle("seek", { trackID, seconds: 65 });
  assert.equal(f.media.currentTime, 65);
  assert.equal(sought.positionSeconds, 65);
  assert.equal(sought.durationSeconds, 92);
  assert.equal(sought.playing, true);
  const paused = await f.transport.handle("pause");
  assert.equal(paused.playing, false);
  const clamped = await f.transport.handle("seek", { trackID, seconds: 123 });
  assert.equal(clamped.positionSeconds, 92);
  assert.equal(clamped.playing, false);
  await f.transport.handle("select", { trackID: album.tracks[1].id });
  assert.equal((await f.transport.handle("seek", { trackID, seconds: 35 })).positionSeconds, 0);
  f.media.duration = Infinity;
  const unknown = await f.transport.handle("seek", { trackID: album.tracks[1].id, seconds: 41 });
  assert.equal(unknown.positionSeconds, 0);
  assert.equal(unknown.durationSeconds, null);
  for (const seconds of [Infinity, NaN, -1, "12", null])
    assert.throws(() => albumIntent("seek", { trackID, seconds }));
  assert.throws(() => albumIntent("seek", { trackID, seconds: 12, url: "anything" }));
});

test("workspace film registration accepts only media for its current owned main frame", async () => {
  let filter, handle;
  const session = { webRequest: { onBeforeRequest(f) { filter = f; } },
    protocol: { handle(_scheme, f) { handle = f; } } };
  const frame = {};
  const current = { id: 19, isDestroyed: () => false, mainFrame: frame };
  let connected = true;
  const presentation = {};
  installWorkspaceFilm(session, () => current, (contents, f) => connected && contents === current && f === frame, "/missing",
    (id, f) => id === 20 && f === presentation);
  const media = { webContentsId: current.id, url: filmURL, resourceType: "media", method: "GET", frame };
  const accepts = request => { let ok; filter(request, result => { ok = !result.cancel; }); return ok; };
  assert.equal(accepts(media), true);
  for (const edit of [{ webContentsId: 20 }, { frame: {} }, { method: "POST" },
    { url: "heinzel-album://film/other" }, { resourceType: "xhr" }])
    assert.equal(accepts({ ...media, ...edit }), false);
  assert.equal(accepts({ ...media, webContentsId: 20, frame: presentation }), true);
  assert.equal(accepts({ ...media, webContentsId: 20, frame: presentation, resourceType: "xhr" }), false);
  connected = false;
  assert.equal(accepts({ ...media, webContentsId: 20, frame: presentation }), false);
  assert.equal(accepts(media), false);
  assert.equal((await handle(new Request(filmURL))).status, 403);
});

test("the audio document admits only the band site's addresses", async () => {
  const html = await readFile(new URL("../src/album-audio.html", import.meta.url), "utf8");
  const media = /media-src ([^;"]*)/.exec(html)[1].split(" ");
  assert.deepEqual(media.filter(source => source.startsWith("https:")), [
    "https://latent-heinzels.heinzel.team/media/sha256/",
    "https://latent-heinzels.com/media/sha256/",
    "https://hard-felt.com/media/sha256/",
  ]);
});

test("the audio document may load a track from the band site's addresses only", async () => {
  const fixture = transportFixture();
  await fixture.transport.handle("play");
  const media = album.tracks[0].media;
  for (const origin of ["https://latent-heinzels.heinzel.team", "https://latent-heinzels.com", "https://hard-felt.com"])
    fixture.filterRequests({ webContentsId: 7, frame: fixture.frame, resourceType: "media", url: origin + media.key },
      decision => assert.equal(decision.cancel, false));
  for (const origin of ["https://latentheinzels.heinzel.team", "https://www.latent-heinzels.com", "https://evil.example"])
    fixture.filterRequests({ webContentsId: 7, frame: fixture.frame, resourceType: "media", url: origin + media.key },
      decision => assert.equal(decision.cancel, true));
  await fixture.transport.handle("pause");
});

test("a download follows one redirect, only to the same object on a listed band host", async () => {
  const { key } = album.tracks[0].media;
  const origin = "https://latent-heinzels.heinzel.team" + key;
  async function fetched(location) {
    const requests = [];
    const fixture = transportFixture(async (url, { redirect }) => {
      requests.push([url, redirect]);
      if (url === origin) return { status: 301, ok: false, url, headers: new Headers({ location }) };
      return { status: 404, ok: false, url };
    });
    await fixture.transport.handle("download");
    while (fixture.transport.snapshot().phase === "downloading") await new Promise(setImmediate);
    assert.equal(fixture.transport.snapshot().phase, "failed");
    return requests;
  }
  for (const host of ["latent-heinzels.com", "hard-felt.com"])
    assert.deepEqual(await fetched(`https://${host}${key}`),
      [[origin, "manual"], [`https://${host}${key}`, "error"]]);
  for (const location of ["https://evil.example" + key, "https://www.latent-heinzels.com" + key,
    "http://latent-heinzels.com" + key, "https://latent-heinzels.com/media/other.mp4", key])
    assert.deepEqual(await fetched(location), [[origin, "manual"]]);
});
