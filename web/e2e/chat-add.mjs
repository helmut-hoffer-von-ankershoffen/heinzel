// The plus of a chat, with real files: a photo that says where it was taken, a HEIC, a PDF, a table, a file that is too
// big, an empty one and a zip; and the connectors behind it, one of which is connected. The real page with a stand-in for hz (the contract of ADR 0214), in Chromium and WebKit on
// a phone, an iPad and a desk, light and dark, with axe on every state. HZ_ADD_PICTURES: a folder for pictures;
// HZ_ADD_ONLY: one engine and width, such as `webkit-390`.
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { chromium, webkit } from "playwright-core";
import { scaled } from "./timing.mjs";
import { journeyServer } from "./vite-server.mjs";

const require = createRequire(import.meta.url);
const axe = readFileSync(require.resolve("axe-core/axe.min.js"), "utf8");
const pictures = process.env.HZ_ADD_PICTURES;
const only = process.env.HZ_ADD_ONLY;
if (pictures) mkdirSync(pictures, { recursive: true });
const pip = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";
const folder = mkdtempSync(join(tmpdir(), "hz-chat-add-"));
const kept = (name, content) => {
  const path = join(folder, name);
  writeFileSync(path, content);
  return path;
};

/** Runs in the page: a photo of a garden bed at the edge of a lawn, `wide` pixels wide. */
function garden(wide) {
  const canvas = Object.assign(document.createElement("canvas"), { width: wide, height: Math.round(wide * 0.75) });
  const paint = canvas.getContext("2d");
  const [w, h] = [canvas.width, canvas.height];
  const fade = (from, to, top, bottom) => {
    const colours = paint.createLinearGradient(0, top, 0, bottom);
    colours.addColorStop(0, from);
    colours.addColorStop(1, to);
    paint.fillStyle = colours;
    paint.fillRect(0, top, w, bottom - top);
  };
  fade("#8fc4e8", "#e8f1ee", 0, h * 0.45);
  let seed = 7;
  const chance = () => {
    seed = (seed * 16807) % 2147483647;
    return seed / 2147483647;
  };
  const dot = (x, y, r, colour) => {
    paint.fillStyle = colour;
    paint.beginPath();
    paint.arc(x, y, r, 0, 7);
    paint.fill();
  };
  for (let n = 0; n < 260; n += 1)
    dot(
      chance() * w,
      h * (0.3 + chance() * 0.16),
      w * (0.02 + chance() * 0.03),
      ["#35633b", "#47794a", "#2c5433"][n % 3],
    );
  fade("#7fae58", "#5d9142", h * 0.45, h * 0.66);
  fade("#6b4a33", "#3f2a1d", h * 0.66, h);
  for (let n = 0; n < 900; n += 1)
    dot(
      chance() * w,
      h * (0.67 + chance() * 0.33),
      w * 0.004 * (0.5 + chance()),
      ["#7d5a40", "#52382a", "#8d6b4e"][n % 3],
    );
  for (let n = 0; n < 5; n += 1) {
    const [x, y] = [w * (0.14 + n * 0.18), h * (0.76 + (n % 2) * 0.06)];
    for (let leaf = 0; leaf < 9; leaf += 1)
      dot(x + (chance() - 0.5) * w * 0.07, y - chance() * h * 0.1, w * 0.017, leaf % 2 ? "#4f8f3f" : "#6fae4d");
    if (n % 2 === 0)
      for (let bloom = 0; bloom < 4; bloom += 1)
        dot(x + (chance() - 0.5) * w * 0.06, y - h * (0.04 + chance() * 0.08), w * 0.011, "#e8694a");
  }
  return new Promise((done) =>
    canvas.toBlob(async (blob) => done(Array.from(new Uint8Array(await blob.arrayBuffer()))), "image/jpeg", 0.92),
  );
}

/** A JPEG's own words about itself: made with a "Larch Phone", in the middle of the Baltic Sea. */
function exif() {
  const u16 = (value) => Buffer.from([value & 255, value >> 8]);
  const u32 = (value) => Buffer.from([value & 255, (value >> 8) & 255, (value >> 16) & 255, value >>> 24]);
  const entry = (tag, type, count, value) => Buffer.concat([u16(tag), u16(type), u32(count), value]);
  const make = Buffer.from("Larch Phone\0");
  const ratio = (...parts) => Buffer.concat(parts.flatMap(([top, bottom]) => [u32(top), u32(bottom)]));
  // The first list has two entries (30 bytes), its text follows at 38, the list of the place at 50.
  const first = [u16(2), entry(0x010f, 2, make.length, u32(38)), entry(0x8825, 4, 1, u32(50)), u32(0)];
  const place = [
    ...[u16(4), entry(1, 2, 2, Buffer.from("N\0\0\0")), entry(2, 5, 3, u32(104))],
    ...[entry(3, 2, 2, Buffer.from("E\0\0\0")), entry(4, 5, 3, u32(128)), u32(0)],
    ...[ratio([55, 1], [12, 1], [30, 1]), ratio([16, 1], [40, 1], [0, 1])],
  ];
  const body = Buffer.concat([Buffer.from("Exif\0\0"), Buffer.from("II*\0"), u32(8), ...[...first, make, ...place]]);
  return Buffer.concat([Buffer.from([0xff, 0xe1, (body.length + 2) >> 8, (body.length + 2) & 255]), body]);
}
/** Its maker, or a list of the place: WebKit writes a block of its own about the colours, without either. */
const saysWhere = (jpeg) => {
  if (jpeg.includes(Buffer.from("Larch Phone"))) return true;
  const start = jpeg.indexOf(Buffer.from("Exif\0\0"));
  if (start < 0) return false;
  const block = jpeg.subarray(start, start + jpeg.readUInt16BE(start - 2));
  return block.includes(Buffer.from([0x88, 0x25, 0, 4])) || block.includes(Buffer.from([0x25, 0x88, 4, 0]));
};

const PDF = `%PDF-1.4
1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj
2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj
3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 300 400]>>endobj
trailer<</Root 1 0 R>>`;

async function files(browser) {
  const page = await browser.newPage();
  const small = Buffer.from(await page.evaluate(garden, 1600));
  const large = Buffer.from(await page.evaluate(garden, 4032));
  await page.close();
  const placed = (jpeg) => Buffer.concat([jpeg.subarray(0, 2), exif(), jpeg.subarray(2)]);
  const photo = kept("IMG_2041.jpeg", placed(large));
  assert.ok(saysWhere(readFileSync(photo)), "the made-up photo says where it was taken");
  const heic = join(folder, "IMG_2042.HEIC");
  if (existsSync("/usr/bin/sips"))
    execFileSync("/usr/bin/sips", ["-s", "format", "heic", photo, "--out", heic], { stdio: "ignore" });
  return {
    photo,
    small: kept("Garden bed.jpg", placed(small)),
    heic: existsSync(heic) ? heic : null,
    pdf: kept("Plants for shade.pdf", PDF),
    csv: kept("Garden budget 2027.csv", "What,Euro\nSoil,48\nPlants,120\nWatering can,19\n"),
    big: kept("All my letters.txt", Buffer.alloc(21_000_000, "a ")),
    empty: kept("Notes.txt", ""),
    zip: kept("Holiday.zip", Buffer.from("PK\u0003\u0004made up")),
    locked: kept("Lease.pdf", `${PDF}\n%locked`),
  };
}

const FOLDERS = {
  "": { name: "", parent: null, files: 0, folders: ["Desktop", "Documents", "Downloads"] },
  Documents: { name: "Documents", parent: "", files: 1240, folders: ["Garden", "Invoices", "Taxes 2026", "Travel"] },
  "Documents/Invoices": { name: "Invoices", parent: "Documents", files: 212, folders: ["2025", "2026"] },
  Desktop: { name: "Desktop", parent: "", files: 0, folders: [] },
};
const HOME = "/Users/pat";

/** Made-up connectors in all their states. */
const PLACES = [
  ["PubMed", "Finds medical and life science papers.", "P", "ready"],
  ["alphaXiv", "Finds scientific papers and answers questions about them.", "aX", "signed-in"],
  ["Recipes", "Looks up recipes and what goes into them.", "R", "ready"],
  ["Weather", "Says what the weather does, hour by hour.", "W", "ready"],
  ["Zapier", "Reaches thousands of other apps through your Zapier account.", "Z", "sign-in"],
  ["Strava", "Reads your own runs and rides.", "S", "expired", "Strava no longer takes the sign-in from 3 December."],
  ["Notion", "Reads and writes your Notion pages.", "N", "sign-in"],
  ["Canva", "Finds and makes designs in your Canva account.", "C", "sign-in"],
  ["Slack", "Reads and writes in your channels.", "S", "in-claude", "Works through your Claude account."],
  ["Bakery", "Orders bread for the week.", "B", "off"],
  [
    "GitHub",
    "Reads and changes issues and code.",
    "G",
    "not-possible",
    "GitHub lets in only apps it knows; hz isn't one yet.",
  ],
].map(([name, about, letter, state, why = ""]) => ({
  ...{
    place: `known:${name.toLowerCase()}`,
    name,
    about,
    letter,
    state,
    why,
    picture: null,
    tools: { P: 4, aX: 21 }[letter] ?? null,
    off_here: false,
  },
  ...{ link: state === "in-claude" ? "https://claude.ai/customize/connectors" : "", needs_files: false },
  ...{ account: "", since: null, signing_in: null, by_itself: "no", yes_as: null, last_used: null, last_fault: null },
  source: "known",
}));

/** hz, as far as this journey needs it. */
function stand(here) {
  const places = PLACES.map((place) => ({ ...place }));
  let flow = null;
  const now = {
    yes: () => (flow = { ...flow, state: "succeeded" }),
    messages: [],
    things: new Map(),
    given: [],
    got: [],
    sent: [],
    slow: 0,
    answer: "",
    hold: null,
    /** Where set, a switch is not answered before it resolves. */
    switched: null,
    asked: [],
  };
  const at = () => new Date().toISOString();
  const none = () => ({ items: [], has_more: false });
  const light = (thing) => ({ ...thing, preview: "" });
  const session = () => ({
    session_id: pip,
    name: "Pip",
    role: "Helps with house and garden.",
    state: "awake",
    appearance: { age: "grown", build: "regular", accessories: ["scarf"], hat: "teal" },
    profile_revision: 1,
    messages: now.messages,
    ...{ pending_actions: [], questions: [], contracts: [], attachments: [], schedule: null, has_more: false },
    costs: { spent_usd: 0, session_max_usd: 2, message_max_usd: 0.2, unknown_turns: 0 },
  });
  const keep = (thing) => {
    const id = `thing-${now.things.size + 1}`;
    const whole = {
      ...{
        id,
        pages: null,
        width: null,
        height: null,
        files: null,
        says: "",
        preview: "",
        sent: false,
        here: true,
        goes_at: null,
      },
      ...thing,
    };
    now.things.set(id, whole);
    return whole;
  };
  const given = () => ({ machine: "Pat's Mac mini", folders: now.given });
  const answers = {
    "/api/heinzel/session": session,
    "/api/heinzel/new-chat": session,
    "/api/system/runner/chat/heinzel-actions": () => [],
    "/api/heinzel/sessions": () => ({ sessions: [{ ...session(), last_seq: 1, updated_at: at(), activity: "idle" }] }),
    "/api/heinzel/level": () => ({
      session_id: pip,
      profile_revision: 1,
      level: "auto",
      provider: null,
      model: null,
      problem: "",
      runs_as: null,
    }),
    "/api/heinzel/jobs": () => ({ session_id: pip, jobs: [], asks: [], runs: [], access: [], problem: null }),
    "/api/heinzel/notification-proposals": none,
    "/api/heinzel/latest-scheduled-agent-proposal": () => null,
    "/api/heinzel/latest-profile-proposal": () => null,
    "/api/heinzel/connected-read-set-proposal": () => null,
    "/api/heinzel/data-rights": () => ({
      session_id: pip,
      ai: "Claude",
      allowed: [],
      questions: [],
      missed: [],
      kept_in: null,
    }),
    "/api/heinzel/adding": () => ({
      ...{ pictures: true, pictures_why: "", folders: true, folders_why: "", most_bytes: 20_000_000, most_files: 10 },
      accept: ["image/*", "application/pdf", "text/plain", "text/csv"],
      endings: [".pdf", ".txt", ".md", ".csv", ".docx", ".xlsx", ".jpg", ".jpeg", ".png", ".heic"],
      ...{ goes_to: "Claude", machine: "Pat's Mac mini" },
    }),
    "/api/heinzel/tool-places": () => ({
      ...{ places, hidden: [], machine: "Pat's Mac mini", here },
      account: { asking: false, could: 25, says: "" },
    }),
    "/api/heinzel/switch-place": async ({ place: id, on, session_id }) => {
      await now.switched;
      const place = places.find((one) => one.place === id);
      if (session_id) place.off_here = !on;
      else place.state = on ? "ready" : "off";
      return { places, hidden: [], machine: "Pat's Mac mini", here };
    },
    "/api/system/connector/connect": ({ name }) => {
      const progress = { url: "https://example.com/authorize", code: "", finish_on: "host", message: "" };
      flow = { id: "flow-1", connector: name, state: "waiting", opened: true, message: "", account: "", progress };
      return flow;
    },
    "/api/system/connector/flow": () => {
      if (flow.state === "succeeded") places.find(({ place }) => place === flow.connector).state = "signed-in";
      return flow;
    },
    "/api/heinzel/file-add": ({ name, content }) => {
      const bytes = Buffer.from(content, "base64");
      now.got.push({ name, bytes });
      if (bytes.includes("%locked"))
        return { status: 400, error: `“${name}” can't be opened: it is locked with a password.` };
      const kind =
        bytes[0] === 0xff || bytes[0] === 0x89
          ? "picture"
          : bytes.includes("%PDF")
            ? "pdf"
            : name.endsWith(".csv")
              ? "table"
              : "text";
      return keep({
        ...{ kind, name, bytes: bytes.length, pages: kind === "pdf" ? 6 : null },
        ...(kind === "picture" ? { width: 1600, height: 1200, picture: content } : { text: bytes.toString() }),
      });
    },
    "/api/heinzel/file-drop": ({ file }) => {
      now.things.delete(file);
      return { files: [...now.things.values()].filter((thing) => !thing.sent) };
    },
    "/api/heinzel/files": () => ({ files: [...now.things.values()].filter((thing) => !thing.sent) }),
    "/api/heinzel/file-view": (_body, query) => {
      const thing = now.things.get(query.get("file"));
      const { picture = "", text = "", width = 0, height = 0, pages } = thing;
      return { picture, text, width, height, page: Number(query.get("page")), pages: pages ?? 1 };
    },
    "/api/heinzel/folders": (_body, query) => {
      const path = (query.get("path") ?? "").replace(`${HOME}/`, "");
      const {
        name,
        parent,
        files: count,
        folders,
      } = FOLDERS[path] ?? { name: path.split("/").at(-1), parent: "", files: 3, folders: [] };
      return {
        ...{ machine: "Pat's Mac mini", name, path: path ? `${HOME}/${path}` : HOME, parent, files: count, closed: "" },
        folders: folders.map((one) => ({ name: one, path: [HOME, path, one].filter(Boolean).join("/") })),
      };
    },
    "/api/heinzel/given-folders": given,
    "/api/heinzel/give-folder": ({ path, change }) => {
      now.given.find((folder) => folder.path === path).change = change;
      return given();
    },
    "/api/heinzel/take-folder": ({ path }) => {
      now.given = now.given.filter((folder) => folder.path !== path);
      return given();
    },
    "/api/heinzel/folder-add": ({ path, change }) =>
      now.given.push({ path, name: path.split("/").at(-1), change, why: "" }) &&
      keep({ kind: "folder", name: path.split("/").at(-1), bytes: 0, files: 212, change }),
    "/api/heinzel/chat": (body) => {
      now.sent.push(body);
      const things = (body.things ?? []).map((id) => light(Object.assign(now.things.get(id), { sent: true })));
      const seq = now.messages.length + 1;
      now.messages.push({
        id: body.request_id,
        seq,
        role: "user",
        text: body.message,
        status: "pending",
        at: at(),
        ...(things.length ? { things } : {}),
      });
      return { session_id: pip, request_id: body.request_id, disposition: "queued", inbox_position: seq };
    },
    "/api/stream/heinzel/answer-chat": async ({ request_id }) => {
      await now.hold;
      const seq = now.messages.length + 1;
      const message = {
        id: `a${seq}`,
        seq,
        role: "assistant",
        text: now.answer,
        status: "completed",
        turn_id: `t${seq}`,
        at: at(),
      };
      now.messages[seq - 2].status = "completed";
      now.messages.push(message);
      return {
        events: `event: result\ndata: ${JSON.stringify({ data: { session_id: pip, request_id, message } })}\n\n`,
      };
    },
  };
  return { now, answers };
}

async function walk(options) {
  const { browser, engine, width, height, mode, made, base } = options;
  const touch = width < 1000;
  const context = await browser.newContext({
    viewport: { width, height },
    ...(touch ? { hasTouch: true, ...(engine === "webkit" || width < 700 ? { isMobile: true } : {}) } : {}),
  });
  if (touch)
    // No browser on a phone or a tablet takes a picture of the screen; a computer that plays one may.
    await context.addInitScript(() => {
      if (navigator.mediaDevices)
        Object.defineProperty(navigator.mediaDevices, "getDisplayMedia", { value: undefined });
    });
  if (engine === "webkit" && touch)
    // What an iPad and an iPhone say of themselves; the pickers follow it.
    await context.addInitScript(() => Object.defineProperty(navigator, "platform", { get: () => "MacIntel" }));
  await context.addInitScript(() => {
    Object.defineProperty(navigator, "maxTouchPoints", {
      get: () => (matchMedia("(pointer: coarse)").matches ? 5 : 0),
    });
  });
  if (engine === "webkit")
    // Playwright can't read a request made of pieces in WebKit (its body is null there): it gets the same as one text.
    await context.addInitScript(() => {
      const { send } = XMLHttpRequest.prototype;
      XMLHttpRequest.prototype.send = function (body) {
        if (body instanceof Blob) void body.text().then((text) => send.call(this, text));
        else send.call(this, body);
      };
    });
  if (!touch)
    // The browser's chooser is a stand-in with a made-up window: this never takes a picture of a real screen.
    await context.addInitScript(() => {
      window.shared = [];
      // On the prototype: WebKit makes `navigator.mediaDevices` anew, and what was set on the old one is gone.
      MediaDevices.prototype.getDisplayMedia = async () => {
        const canvas = Object.assign(document.createElement("canvas"), { width: 1200, height: 800 });
        const paint = canvas.getContext("2d");
        const draw = () => {
          paint.fillStyle = "#e8f1ee";
          paint.fillRect(0, 0, 1200, 800);
          paint.fillStyle = "#35633b";
          paint.font = "64px sans-serif";
          paint.fillText("A made-up window", 80, 160);
        };
        draw();
        setInterval(draw, 50);
        const stream = canvas.captureStream(20);
        window.shared.push(stream);
        return stream;
      };
    });
  const page = await context.newPage();
  const errors = [];
  page.on("pageerror", (error) => errors.push(String(error)));
  const hz = stand(!touch);
  const asked = hz.now.asked;
  await page.route(
    (url) => url.pathname.startsWith("/api/"),
    async (route) => {
      const url = new URL(route.request().url());
      asked.push(url.pathname);
      if (url.pathname.endsWith("/file-add") && hz.now.slow) await new Promise((done) => setTimeout(done, hz.now.slow));
      const body = await hz.answers[url.pathname]?.(route.request().postDataJSON(), url.searchParams);
      if (body?.events) await route.fulfill({ contentType: "text/event-stream", body: body.events });
      else if (body === undefined)
        await route.fulfill({ status: 404, json: { error: `no answer for ${url.pathname}` } });
      else await route.fulfill({ status: Number.isInteger(body?.status) ? body.status : 200, json: body });
    },
  );
  await page.goto(`${base}/e2e/chat-add.html?mode=${mode}&heinzel=${pip}`);
  const press = (target) => (touch ? target.tap() : target.click());
  let shot = 0;
  /** Whether a finger 21 px beside the middle of a small button still meets it, on all four sides. */
  const reached = (button) => {
    const { left, top, width, height } = button.getBoundingClientRect();
    const [x, y] = [left + width / 2, top + height / 2];
    return [
      [x - 21, y],
      [x + 21, y],
      [x, y - 21],
      [x, y + 21],
    ].every(([over, down]) => button.contains(document.elementFromPoint(over, down)));
  };
  const sound = async (state) => {
    await page.evaluate(() =>
      Promise.all(
        document
          .getAnimations()
          .filter((one) => one.effect.getTiming().iterations !== Infinity)
          .map((one) => one.finished.catch(() => null)),
      ),
    );
    shot += 1;
    if (pictures)
      await page.screenshot({
        path: `${pictures}/${String(shot).padStart(2, "0")}-${state}-${engine}-${width}-${mode}.png`,
      });
    await page.evaluate(axe);
    const violations = await page.evaluate(async () => {
      const found = await window.axe.run(document.body, {
        runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"] },
      });
      return found.violations.map(
        (item) => `${item.id}: ${item.nodes.map((node) => node.target.join(" ")).join("; ")}`,
      );
    });
    assert.deepEqual(violations, [], `axe on ${state} in ${mode} at ${width}`);
    if (!touch) return;
    const parts = page.locator("[data-chat-field], [role=menu], dialog[open]");
    for (const button of await parts.getByRole("button").or(page.getByRole("menuitem")).all()) {
      const box = (await button.isVisible()) && (await button.boundingBox());
      if (box)
        assert.ok(
          (box.height >= 41.5 && box.width >= 43.5) || (await button.evaluate(reached)),
          `a finger meets ${await button.getAttribute("aria-label")} in ${state}: ${box.width}x${box.height}`,
        );
    }
  };
  const field = page.getByRole("textbox", { name: "Message Pip" });
  const plus = page.getByRole("button", { name: "Add files, photos or connectors" });
  const send = page.getByRole("button", { name: "Send", exact: true });
  const menu = page.getByRole("menu", { name: "Add to your message" });
  const row = page.getByRole("list", { name: "Goes with your message" });
  await field.waitFor();
  await page.waitForFunction(() => document.querySelector("textarea")?.disabled === false);

  // One line to write in and its buttons close under it, until one writes more (e2e/chat-box.mjs measures it), and
  // nothing asked for the plus before anybody pressed it.
  assert.ok((await page.locator("[data-chat-field]").boundingBox()).height <= 84, "the field is one line high");
  const heights = () => field.evaluate((box) => [box.offsetHeight, box.parentElement.offsetHeight]);
  const [low] = await heights();
  await field.fill("Three lines\nof a letter\nto the school");
  const [high, around] = await heights();
  assert.ok(high > low + 20, `the field grows with its text: ${low} to ${high}`);
  assert.equal(around, high, "what is drawn over the field is as high as the field");
  await field.fill("");
  assert.equal((await heights())[0], low, "the field is one line high again when it is empty");
  assert.ok(await send.isDisabled(), "nothing to send yet");
  assert.ok(!asked.some((path) => /adding|files|folders/.test(path)), "the plus asks hz for nothing before it is used");
  await sound("empty");

  await press(plus);
  await menu.waitFor();
  const words = await menu.getByRole("menuitem").evaluateAll((items) => items.map((item) => item.dataset.find));
  assert.deepEqual(
    words.filter((word) => word !== "Take a photo"),
    [...(touch ? [] : ["Screenshot"]), "Add files or photos", "Add a folder", "Connectors"],
  );
  if (engine === "webkit" && touch) assert.equal(words[2], "Take a photo");
  await menu.getByText("4 on").waitFor();
  await sound("menu");
  await page.keyboard.press("Escape");
  await menu.waitFor({ state: "hidden" });
  assert.ok(await plus.evaluate((node) => node === document.activeElement), "Escape gives the focus back to the plus");
  // With the keyboard alone.
  await page.keyboard.press("Enter");
  await menu.waitFor();
  await page.keyboard.press("End");
  assert.match(await page.evaluate(() => document.activeElement.textContent), /Connectors/);
  await page.keyboard.press("ArrowDown");
  assert.match(await page.evaluate(() => document.activeElement.textContent), touch ? /files or photos/ : /Screenshot/);
  await page.keyboard.press("c");
  await page.keyboard.press("ArrowRight");
  const connectors = page.getByRole("dialog", { name: "Connectors" });
  await connectors.waitFor();
  await page.keyboard.press("Escape");
  await connectors.waitFor({ state: "hidden" });
  await menu.waitFor();
  assert.match(await page.evaluate(() => document.activeElement.textContent), /Connectors/, "back to its line");
  await page.keyboard.press("Escape");
  await menu.waitFor({ state: "hidden" });

  if (!touch) {
    // One picture of what was chosen hangs beside the message, unsent, and the sharing has ended.
    const standIn = () => navigator.mediaDevices.getDisplayMedia.toString().includes("A made-up window");
    assert.ok(await page.evaluate(standIn), "the real chooser is never opened");
    await field.press("ControlOrMeta+Shift+S");
    await row.locator('[data-thing="here"] img').waitFor();
    assert.equal(hz.now.got[0].name, "Screenshot.png");
    assert.equal(hz.now.got[0].bytes.readUInt32BE(16), 1200, "as wide as the window");
    assert.equal(hz.now.sent.length, 0, "a screenshot is not sent by itself");
    const live = () =>
      window.shared.flatMap((one) => one.getTracks()).filter((one) => one.readyState === "live").length;
    assert.equal(await page.evaluate(live), 0, "the sharing ended");
    await sound("screenshot");
    await page.getByRole("button", { name: "Take out Screenshot.png" }).click();
    await row.waitFor({ state: "hidden" });
    hz.now.got.length = 0;
  }

  /** Press the plus and a line of its menu, and hand over these files. */
  const pick = async (paths) => {
    await press(plus);
    await menu.waitFor();
    const chooser = page.waitForEvent("filechooser");
    await press(menu.getByRole("menuitem", { name: "Add files or photos" }));
    await (await chooser).setFiles(paths);
  };
  // A photo goes up: its picture stands there at once, and it can't be sent before it is there.
  hz.now.slow = 1200;
  await field.fill("What could I plant in this bed? It gets sun until noon.");
  await pick([made.small]);
  await row.locator('[data-thing="going"] img').waitFor();
  assert.ok(await send.isDisabled(), "it is still on its way");
  await sound("going");
  await row.locator('[data-thing="here"]').waitFor({ timeout: scaled(15000) });
  hz.now.slow = 0;
  await page.getByText("Goes to Claude when you press Send, not before.").waitFor();
  assert.ok(!saysWhere(hz.now.got[0].bytes), "where the photo was taken stays behind");
  assert.ok(await field.evaluate((node) => node === document.activeElement), "one writes on");
  await sound("photo");

  await pick([made.pdf, made.csv]);
  await row.locator('[data-thing="here"]').nth(2).waitFor();
  await page.getByText("3 files", { exact: true }).waitFor();
  await sound("several");
  // What is refused says why, and the others stay.
  await pick([made.zip, made.empty, made.big, made.locked]);
  await row.locator('[data-thing="refused"]').nth(3).waitFor();
  const refused = await row.locator('[data-thing="refused"]').allTextContents();
  assert.deepEqual(
    refused.map((text) => text.trim()),
    [
      "“Holiday.zip” can’t be read here. Photos, PDFs, texts and tables can.",
      "“Notes.txt” is empty.",
      "“All my letters.txt” is too big. 20 MB is the most.",
      "“Lease.pdf” can't be opened: it is locked with a password.",
    ],
  );
  assert.equal(
    hz.now.got.filter(({ name }) => /zip|Notes|letters/.test(name)).length,
    0,
    "none of these left the page",
  );
  assert.ok(await send.isEnabled(), "they don't hold up the rest");
  assert.ok(
    await row.evaluate(
      (list) => list.firstElementChild.getBoundingClientRect().left >= list.getBoundingClientRect().left,
    ),
    "what is refused is in sight, and nothing is cut off at the left",
  );
  await sound("refused");
  for (let left = 4; left > 0; left -= 1)
    await press(row.locator('[data-thing="refused"]').first().getByRole("button"));
  await page.waitForFunction(() => document.querySelectorAll("[data-thing]").length === 3);

  // Large: the photo, and back to where one was.
  await press(row.getByRole("button", { name: "Look at Garden bed.jpg" }));
  const large = page.getByRole("dialog", { name: "Garden bed.jpg" });
  await large.getByRole("img").waitFor();
  await sound("large");
  await page.keyboard.press("Escape");
  await large.waitFor({ state: "hidden" });

  // It goes, and stands in the person's bubble from the same frame on.
  hz.now.answer =
    "Sun until noon and shade after that suits **hydrangeas**, **cranesbill** and **lady's mantle**. From your list I would take three of each: that stays under the 120 euros you planned.";
  let go;
  hz.now.hold = new Promise((done) => (go = done));
  await press(send);
  const bubble = page.locator('[data-message-speaker="you"]').last();
  await bubble.getByRole("button", { name: "Look at Garden bed.jpg" }).locator("img").waitFor();
  assert.equal(await row.count(), 0, "the row is empty");
  await page.getByRole("button", { name: "Stop", exact: true }).waitFor();
  await sound("sending");
  go();
  await page.getByText("hydrangeas").waitFor();
  // In the order one added them, whichever was up first.
  assert.deepEqual(
    hz.now.sent[0].things.map((id) => hz.now.things.get(id).name),
    ["Garden bed.jpg", "Plants for shade.pdf", "Garden budget 2027.csv"],
  );
  await sound("answered");
  await page.reload();
  await bubble.getByRole("button", { name: "Look at Garden bed.jpg" }).locator("img").waitFor();
  await sound("after-reload");

  // Only a photo, a large one and with its place, pasted; then a HEIC, which WebKit can read.
  await field.waitFor();
  await page.waitForFunction(() => document.querySelector("textarea")?.disabled === false);
  await pick([made.photo]);
  await row.locator('[data-thing="here"]').waitFor({ timeout: scaled(20000) });
  const got = hz.now.got.at(-1);
  assert.ok(!saysWhere(got.bytes), "a large photo's place stays behind too");
  assert.equal(await page.getByText("Goes to Claude").count(), 0, "that is said once");
  if (engine === "webkit" && made.heic) {
    await pick([made.heic]);
    await row
      .locator('[data-thing="here"]')
      .nth(1)
      .waitFor({ timeout: scaled(20000) });
    assert.equal(hz.now.got.at(-1).bytes[0], 0xff, "a HEIC goes up as a JPEG");
    await press(row.locator('[data-thing="here"]').nth(1).getByRole("button").last());
    await row.locator('[data-thing="here"]').nth(1).waitFor({ state: "hidden" });
  }
  // Not sent, and still there after a reload.
  await page.reload();
  await row.locator('[data-thing="here"]').first().waitFor();
  hz.now.answer = "Nice: the soil looks dry on the left. Water it before you plant.";
  await press(send);
  await page.getByText("the soil looks dry").waitFor();
  assert.equal(hz.now.sent[1].message, "");
  // Also where hz has to be asked for its picture, as on another device.
  await page.reload();
  const wide = await bubble
    .locator("img")
    .first()
    .evaluate((picture) => picture.getBoundingClientRect().width);
  assert.ok(wide > 150, `a photo alone is large in the bubble, not ${wide} px`);

  // Files over the chat: a place to let them go, and a folder that is dropped says how it goes.
  const drag = async (type) =>
    page.evaluate((name) => {
      const data = new DataTransfer();
      data.items.add(new File(["Water the beds on Monday."], "To do.txt", { type: "text/plain" }));
      document
        .querySelector("[data-chat]")
        .dispatchEvent(new DragEvent(name, { dataTransfer: data, bubbles: true, cancelable: true }));
    }, type);
  await drag("dragover");
  await page.locator("[data-drop-place]").waitFor();
  if (pictures) await page.screenshot({ path: `${pictures}/30-drop-${engine}-${width}-${mode}.png` });
  await drag("drop");
  await page.locator("[data-drop-place]").waitFor({ state: "hidden" });
  await row.getByText("To do.txt").waitFor();
  await page.evaluate(() => {
    const data = new DataTransfer();
    data.items.add(
      new File(
        [
          Uint8Array.from(
            atob("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="),
            (letter) => letter.charCodeAt(0),
          ),
        ],
        "image.png",
        { type: "image/png" },
      ),
    );
    const event = new ClipboardEvent("paste", { bubbles: true, cancelable: true });
    Object.defineProperty(event, "clipboardData", { value: data });
    document.querySelector("textarea").dispatchEvent(event);
  });
  await row.getByText("Pasted picture.png").waitFor();

  // A folder of the Mac hz runs on, one press per level.
  await press(plus);
  await press(menu.getByRole("menuitem", { name: "Add a folder" }));
  const folders = page.getByRole("dialog");
  await press(folders.getByRole("button", { name: "Documents" }));
  await press(folders.getByRole("button", { name: "Invoices" }));
  await folders.getByText("212 files Pip could read, folders inside included.").waitFor();
  await sound("folder");
  // To look is chosen already; the other choice is one press away.
  await folders.getByRole("radio", { name: "Look", exact: true, checked: true }).waitFor();
  await press(folders.getByRole("radio", { name: "Look and change" }));
  await folders.getByRole("radio", { name: "Look and change", checked: true }).waitFor();
  await sound("folder-change");
  await press(folders.getByRole("button", { name: "Give this folder" }));
  await folders.waitFor({ state: "hidden" });
  await row.getByText("212 files, may change").waitFor();
  await sound("folder-added");

  // The connectors: what works stands first, one press connects another, and one is picked for the next message.
  await press(plus);
  await press(menu.getByRole("menuitem", { name: "Connectors" }));
  await connectors.getByRole("button", { name: "Connect Zapier" }).waitFor();
  await connectors.getByRole("button", { name: "Use the 25 connected in your Claude account" }).waitFor();
  await connectors.getByRole("button", { name: "Connect in Claude: Slack" }).waitFor();
  await sound("connectors");
  await press(connectors.getByRole("button", { name: "Connect Zapier" }));
  await connectors
    .getByText(touch ? "Say yes in the browser on Pat's Mac mini." : "Waiting for the browser…")
    .waitFor();
  await sound("connecting");
  hz.now.yes();
  // Back in the chat with it, ready to ask.
  await page.getByText("Zapier is there. Ask me something with it.").waitFor({ timeout: scaled(10000) });
  await connectors.waitFor({ state: "hidden" });
  await page.getByText("with Zapier").waitFor();
  await page.waitForFunction(() => document.activeElement?.tagName === "TEXTAREA");
  await sound("connected");
  await press(page.getByRole("button", { name: "Leave out Zapier" }));
  await page.getByText("Zapier is there.").waitFor({ state: "hidden" });
  await press(plus);
  await press(menu.getByRole("menuitem", { name: "Connectors" }));
  await connectors.getByRole("switch", { name: "Zapier in this chat", checked: true }).waitFor();
  await press(connectors.getByRole("button", { name: "Need another way (1)" }));
  await connectors.getByText("GitHub lets in only apps it knows").scrollIntoViewIfNeeded();
  // With a whole row under the search field, which stays: of a row half behind it, axe would measure the other half.
  await connectors.evaluate((box) => {
    const stays = [...box.querySelectorAll("*")].filter((one) => getComputedStyle(one).position === "sticky");
    const edge = Math.max(...stays.map((one) => one.getBoundingClientRect().bottom));
    const cut = [...box.querySelectorAll("[data-row]")]
      .map((row) => row.getBoundingClientRect())
      .find(({ top, bottom }) => top < edge && bottom > edge);
    if (cut) box.scrollTop -= edge - cut.top;
  });
  await sound("another-way");
  // One that is off is on with one press, by the keyboard too, and its row stays where it stands.
  const order = () => connectors.locator("[data-row]").evaluateAll((rows) => rows.map((one) => one.dataset.row));
  const before = await order();
  const bakery = connectors.getByRole("switch", { name: "Bakery in this chat" });
  await bakery.focus();
  await page.keyboard.press("Enter");
  await connectors.getByRole("switch", { name: "Bakery in this chat", checked: true }).waitFor();
  // And one that works can be left out of this chat alone.
  const pubmed = connectors.getByRole("switch", { name: "PubMed in this chat" });
  await press(pubmed);
  await connectors.getByRole("switch", { name: "PubMed in this chat", checked: false }).waitFor();
  assert.deepEqual(await order(), before, "no row jumps");
  await pubmed.scrollIntoViewIfNeeded();
  await sound("off-in-this-chat");
  // The switch turns with the press; the row can be picked only once hz has answered, which here comes late.
  let answer;
  hz.now.switched = new Promise((done) => (answer = done));
  await press(pubmed);
  await connectors.getByRole("switch", { name: "PubMed in this chat", checked: true }).waitFor();
  await connectors.getByRole("searchbox").or(connectors.getByRole("textbox")).fill("papers");
  assert.deepEqual(await order(), ["known:pubmed", "known:alphaxiv"]);
  // By its name: until hz has answered, PubMed's row is no button yet, and the first one that is one is another's.
  const picking = press(connectors.locator('[data-row="known:pubmed"] [data-place-pick]'));
  answer();
  await picking;
  await connectors.waitFor({ state: "hidden" });
  await page.getByText("with PubMed").waitFor();
  await field.fill("What helps against black spots on roses?");
  await sound("picked");
  await press(send);
  await page.waitForFunction(() => !document.querySelector("[data-chat-field]").textContent.includes("with PubMed"));
  await page.waitForTimeout(100);
  assert.equal(hz.now.sent.at(-1).place_first, "known:pubmed");

  // What it was given is changed and taken back where its page shows it.
  hz.now.given.push({
    path: `${HOME}/Letters`,
    name: "Letters",
    change: false,
    why: "It is no longer there: it was moved.",
  });
  await page.evaluate((id) => import("/e2e/chat-add-folders.tsx").then(({ mount }) => mount(id, "Pip")), pip);
  const folder = page.getByRole("radiogroup", { name: "Invoices" });
  await folder.getByRole("radio", { name: "Look and change", checked: true }).waitFor();
  await sound("given-folders");
  await press(folder.getByRole("radio", { name: "Look", exact: true }));
  await folder.getByRole("radio", { name: "Look", exact: true, checked: true }).waitFor();
  assert.equal(hz.now.given[0].change, false);
  await press(page.getByRole("button", { name: "Take back Invoices" }));
  await page.getByText("Taken back. Pip can't open it any more.").waitFor();
  await folder.waitFor({ state: "detached" });
  await sound("taken-back");
  assert.deepEqual(errors, []);
  await context.close();
}

const server = await journeyServer("chat-add", { configFile: "vite.config.ts" });
await server.listen();
const base = `http://127.0.0.1:${server.httpServer.address().port}`;
const done = [];
const failed = [];
try {
  for (const [engine, type] of Object.entries({ chromium, webkit })) {
    if (only && !only.startsWith(engine)) continue;
    const browser = await type.launch({ headless: true });
    try {
      const made = await files(browser);
      for (const [width, height, mode] of engine === "chromium"
        ? [
            [390, 844, "light"],
            [820, 1180, "dark"],
            [1280, 844, "light"],
          ]
        : [
            [390, 844, "dark"],
            [820, 1180, "light"],
            [1280, 844, "dark"],
          ]) {
        if (only && only !== engine && only !== `${engine}-${width}`) continue;
        // One that fails doesn't hide what the others show.
        await walk({ browser, engine, width, height, mode, made, base }).catch((error) => {
          failed.push(`${engine}-${width}: ${error.stack ?? error}`);
        });
        done.push({ browser: engine, width, mode });
      }
    } finally {
      await browser.close();
    }
  }
} finally {
  await server.close();
}
console.log(JSON.stringify(done));
assert.deepEqual(failed, []);
