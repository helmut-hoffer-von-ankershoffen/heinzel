// One AI key on all of the person's Macs, in the key's dialog (ADR 0212). The Mac app is a stand-in with made-up Macs.
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { SchemaAccessList, SchemaAccessOption } from "@/api/client";
import { config, shell } from "@/test/fixtures";
import { expectAccessible, mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";
import type { SharedKeyFacts } from "./sharedKey";

const KEY = "sk-made-up-for-a-test";
const usual = { all_month_max_usd: 20, session_max_usd: 10, message_max_usd: 1, jobs_day_max_usd: 1 };
const now = () => new Date().toISOString();
const nobody: SharedKeyFacts = { copies: [], readable: true, here: false };
const offered = (fields: Partial<NonNullable<SharedKeyFacts["offer"]>> = {}): NonNullable<SharedKeyFacts["offer"]> => ({
  from: "Example Air",
  at: now(),
  mine: false,
  used: false,
  newer: true,
  ...fields,
});
const copy = (name: string, state: SharedKeyFacts["copies"][number]["state"], here = false) => ({
  name,
  state,
  here,
  at: now(),
});

/** hz with one AI that takes a key, and the Mac app: what it was asked, in order, together with what hz was asked. */
function mac({
  kept = false,
  facts = nobody,
  app = true,
  answer = (_action: string): SharedKeyFacts => facts,
  refuse,
  values = { ...usual },
  saving = async () => undefined,
}: {
  kept?: boolean;
  facts?: SharedKeyFacts;
  app?: boolean;
  answer?: (action: string) => SharedKeyFacts;
  refuse?: Record<string, string>;
  values?: Record<string, number>;
  saving?: () => Promise<unknown>;
} = {}) {
  const log: string[] = [];
  const asked: Record<string, unknown>[] = [];
  const state = { kept };
  const option = (): SchemaAccessOption => ({
    name: "bridge",
    title: "Example bridge",
    summary: "for tests",
    module: "ai.access",
    plugin: null,
    in_use: false,
    status: "signed in",
    detail: "",
    fix: "",
    models: [],
    runner: null,
    hosts: [],
    last_test: null,
    needs: "",
    goes_to: "Example",
    setup: "plugin-model",
    client: null,
    core_engine: true,
    heinzels: true,
    limits: true,
    key: state.kept ? "kept" : "missing",
  });
  mockApi({
    ...shell,
    "/api/system/info": { version: "0.0.0", platform: "macOS-27.2.1-arm64" },
    "/api/system/config/show": () => ({
      ...config,
      settings: Object.entries(values).map(([key, value]) => ({
        ...config.settings[0],
        section: "heinzel",
        key,
        value,
        default: usual[key as keyof typeof usual],
        source: "user",
      })),
    }),
    "/api/system/config/set": async (request: Request) => {
      await saving();
      const { key, value } = Object.fromEntries(new URL(request.url).searchParams);
      values[String(key).replace("heinzel.", "")] = Number(value);
      log.push(`${key}=${value}`);
      return "config.toml";
    },
    "/api/ai/access/list": (): SchemaAccessList => ({ selected: "claude-code", options: [option()], uses: [] }),
    "/api/ai/access/set-plugin-key": () => {
      log.push("hz keeps");
      state.kept = true;
      return { stored: true };
    },
    "/api/ai/access/remove-plugin-key": () => {
      log.push("hz removes");
      state.kept = false;
      return { stored: false };
    },
  });
  if (app)
    (window as Window & { heinzelDesktop?: object }).heinzelDesktop = {
      keys: async (request: Record<string, unknown>) => {
        asked.push(request);
        const action = String(request.action);
        if (action !== "facts") log.push(action === "press" ? `press ${request.act}` : `app ${action}`);
        if (refuse?.[action]) throw new Error(refuse[action]);
        return action === "press" ? "a-press" : JSON.stringify(answer(action));
      },
    };
  return { log, asked, values };
}

async function dialogOf() {
  const user = userEvent.setup();
  renderAt("/doctor?settings=ai");
  await user.click(await screen.findByRole("button", { name: "Set up Example bridge" }));
  const dialog = await screen.findByRole("dialog", { name: "Set up Example bridge" });
  return { user, dialog, here: within(dialog) };
}
const SWITCH = "Use it on my other Macs too";

describe("one key on all my Macs", () => {
  it("is off at first and says what macOS will ask before the press that brings the question", async () => {
    let shared = false;
    const { log, asked } = mac({
      kept: true,
      answer: (action) => {
        shared ||= action === "share";
        return shared
          ? {
              ...nobody,
              here: true,
              offer: offered({ mine: true, used: true, newer: false }),
              copies: [copy("Example Air", "uses", true)],
            }
          : { ...nobody, here: true };
      },
    });
    const { user, dialog, here } = await dialogOf();
    const toggle = await here.findByRole("switch", { name: SWITCH });
    expect(toggle).toHaveAttribute("aria-checked", "false");
    expect(here.getByText(/macOS then asks once for this Mac's login password/)).toBeInTheDocument();
    expect(log).toEqual([]);
    await user.click(toggle);
    await waitFor(() => expect(toggle).toHaveAttribute("aria-checked", "true"));
    expect(log).toEqual(["press share", "app share"]);
    expect(asked.find((request) => request.action === "share")).toEqual({
      action: "share",
      option: "bridge",
      press: "a-press",
    });
    expect(here.queryByText(/login password/)).not.toBeInTheDocument();
    expect(here.getByText(/with \$20 on each of 2 Macs, up to \$40 a month together/)).toBeInTheDocument();
    await expectAccessible(dialog);
  });

  it("leaves everything as it was when macOS is told no", async () => {
    const { log } = mac({ kept: true, facts: { ...nobody, here: true }, refuse: { share: "refused" } });
    const { user, here } = await dialogOf();
    await user.click(await here.findByRole("switch", { name: SWITCH }));
    expect(await here.findByRole("alert")).toHaveTextContent("macOS didn't give the app the key. Nothing changed.");
    expect(here.getByRole("switch", { name: SWITCH })).toHaveAttribute("aria-checked", "false");
    expect(log).toEqual(["press share", "app share"]);
  });

  it("shares a new key only after hz keeps it, at the limits shown, and the key goes nowhere else", async () => {
    const { log, asked } = mac();
    const { user, here } = await dialogOf();
    await user.type(here.getByLabelText("API key"), KEY);
    await user.click(await here.findByRole("switch", { name: SWITCH }));
    expect(here.queryByText(/login password/)).not.toBeInTheDocument();
    expect(log).toEqual([]);
    await user.clear(here.getByLabelText("All Heinzels together, a month"));
    await user.type(here.getByLabelText("All Heinzels together, a month"), "15");
    expect(here.getByText(/with \$15 on each of 2 Macs, up to \$30 a month together/)).toBeInTheDocument();
    await user.click(here.getByRole("button", { name: "Keep this key" }));
    await waitFor(() => expect(log).toContain("app share"));
    expect(log).toEqual(["press share", "heinzel.all_month_max_usd=15", "hz keeps", "app share"]);
    expect(asked.filter((request) => JSON.stringify(request).includes(KEY)).map((request) => request.action)).toEqual([
      "share",
    ]);
    expect(document.body.innerHTML).not.toContain(KEY);
  });

  it("keeps a new key on this Mac alone while the switch is off", async () => {
    const { log } = mac();
    const { user, here } = await dialogOf();
    await user.type(here.getByLabelText("API key"), KEY);
    await user.click(here.getByRole("button", { name: "Keep this key" }));
    await waitFor(() => expect(log).toEqual(["hz keeps"]));
  });

  it("says that the key is kept but not shared when the app can't share it", async () => {
    mac({ refuse: { share: "cloud" } });
    const { user, here } = await dialogOf();
    await user.type(here.getByLabelText("API key"), KEY);
    await user.click(await here.findByRole("switch", { name: SWITCH }));
    await user.click(here.getByRole("button", { name: "Keep this key" }));
    expect(
      await here.findByText(/The key is kept on this Mac, but not shared\. iCloud Keychain didn't answer/),
    ).toBeInTheDocument();
  });

  it("offers another Mac's key on the card with its limits, and takes it with one press", async () => {
    const { log } = mac({ facts: { ...nobody, offer: offered() } });
    const user = userEvent.setup();
    renderAt("/doctor?settings=ai");
    expect(await screen.findByText("Example bridge key from Example Air, shared today.")).toBeInTheDocument();
    expect(
      screen.getByText(/At most \$20 a month for all Heinzels on this Mac, \$10 for each, \$1 an answer and \$1 a day/),
    ).toBeInTheDocument();
    expect(log).toEqual([]);
    await user.click(screen.getByRole("button", { name: "Use it here" }));
    await waitFor(() => expect(log).toEqual(["press take", "app take"]));
  });

  it("takes no key while other limits hold than the ones the card names", async () => {
    const { log, values } = mac({ facts: { ...nobody, offer: offered() } });
    const user = userEvent.setup();
    renderAt("/doctor?settings=ai");
    const take = await screen.findByRole("button", { name: "Use it here" });
    values.all_month_max_usd = 500;
    await user.click(take);
    expect(await screen.findByText(/These are the limits in force: something else has set them/)).toBeInTheDocument();
    expect(await screen.findByText(/At most \$500 a month/)).toBeInTheDocument();
    expect(log).toEqual(["press take"]);
  });

  it("calls a key newer where an older one is kept, and saves the limits typed beside it first", async () => {
    const { log } = mac({ kept: true, facts: { ...nobody, here: true, offer: offered() } });
    const { user, here } = await dialogOf();
    expect(await here.findByText("A newer Example bridge key from Example Air, shared today.")).toBeInTheDocument();
    await user.clear(here.getByLabelText("Each Heinzel, a month"));
    await user.type(here.getByLabelText("Each Heinzel, a month"), "5");
    await user.click(here.getByRole("button", { name: "Use it here" }));
    await waitFor(() => expect(log).toEqual(["press take", "heinzel.session_max_usd=5", "app take"]));
  });

  it("takes nothing more from the form while it saves the limits for another Mac's key", async () => {
    let go = () => {};
    const { log } = mac({
      facts: { ...nobody, offer: offered() },
      saving: () => new Promise((resolve) => (go = () => resolve(undefined))),
    });
    const { user, here } = await dialogOf();
    await user.clear(here.getByLabelText("Each Heinzel, a month"));
    await user.type(here.getByLabelText("Each Heinzel, a month"), "5");
    await user.click(await here.findByRole("button", { name: "Use it here" }));
    await waitFor(() => expect(here.getByLabelText("All Heinzels together, a month")).toBeDisabled());
    expect(here.getByLabelText("API key")).toBeDisabled();
    expect(log).toEqual(["press take"]);
    go();
    await waitFor(() => expect(log).toEqual(["press take", "heinzel.session_max_usd=5", "app take"]));
  });

  it("asks for the press again when the app saw none, and keeps no key", async () => {
    const { log } = mac({ refuse: { press: "press" } });
    const { user, here } = await dialogOf();
    await user.type(here.getByLabelText("API key"), KEY);
    await user.click(await here.findByRole("switch", { name: SWITCH }));
    await user.click(here.getByRole("button", { name: "Keep this key" }));
    expect(await here.findByRole("alert")).toHaveTextContent("Please press once more.");
    expect(log).toEqual(["press share"]);
  });

  it("offers no switch for an AI whose key hz can't name", async () => {
    const { asked } = mac({ kept: true, refuse: { facts: "hz" } });
    const { here } = await dialogOf();
    await waitFor(() => expect(asked.length).toBeGreaterThan(0));
    expect(here.queryByRole("switch", { name: SWITCH })).not.toBeInTheDocument();
    expect(here.queryByText(/hz on this Mac didn't take/)).not.toBeInTheDocument();
  });

  it("names every Mac that still has a key taken back, and never says removed everywhere before that", async () => {
    let facts: SharedKeyFacts = {
      ...nobody,
      here: true,
      offer: offered({ mine: true, used: true, newer: false }),
      copies: [copy("Example Air", "uses", true), copy("Example Mini", "uses"), copy("Example Pro", "uses")],
    };
    const { log } = mac({
      kept: true,
      answer: (action) => {
        if (action === "everywhere")
          facts = {
            ...nobody,
            copies: [copy("Example Air", "gone", true), copy("Example Mini", "gone"), copy("Example Pro", "waits")],
          };
        return facts;
      },
    });
    const { user, here } = await dialogOf();
    expect(await here.findByText(/with \$20 on each of 3 Macs, up to \$60 a month together/)).toBeInTheDocument();
    await user.click(here.getByRole("button", { name: "Remove the kept key" }));
    expect(here.getByText(/To stop it everywhere at once, delete the key at Example too/)).toBeInTheDocument();
    expect(log).toEqual([]);
    // Three answers with their words are wider than a phone: they take a second line, so that Cancel stays in reach.
    expect(here.getByRole("button", { name: "Cancel" }).closest("[data-pane-actions]")).toHaveClass("flex-wrap");
    await user.click(here.getByRole("button", { name: "Remove on all my Macs" }));
    expect(await here.findByText(/Example Pro: still has the key; you took it back today/)).toBeInTheDocument();
    expect(here.getByText(/Example Mini: removed today/)).toBeInTheDocument();
    expect(here.getByText(/Not removed everywhere yet/)).toBeInTheDocument();
    expect(here.queryByText(/Every Mac in this list has removed/)).not.toBeInTheDocument();
    expect(log).toEqual(["press everywhere", "app everywhere"]);
    facts = { ...facts, copies: facts.copies.map((one) => ({ ...one, state: "gone" as const })) };
    window.dispatchEvent(new Event("visibilitychange"));
    expect(
      await here.findByText(/Every Mac in this list has removed its copy/, undefined, { timeout: 8000 }),
    ).toBeInTheDocument();
  });

  it("says which Mac still works with the key before this one, and counts it in the sum", async () => {
    mac({
      kept: true,
      facts: {
        ...nobody,
        here: true,
        offer: offered({ mine: true, used: true, newer: false }),
        copies: [copy("Example Air", "uses", true), copy("Example Mini", "older"), copy("Example Pro", "uses")],
      },
    });
    const { here } = await dialogOf();
    expect(await here.findByText(/Example Mini: still uses the key before this one, since today/)).toBeInTheDocument();
    expect(here.getByText(/with \$20 on each of 3 Macs, up to \$60 a month together/)).toBeInTheDocument();
  });

  it("removes it here alone, or takes it back from the others and keeps it here, as chosen", async () => {
    const facts: SharedKeyFacts = {
      ...nobody,
      here: true,
      offer: offered({ mine: true, used: true, newer: false }),
      copies: [copy("Example Air", "uses", true), copy("Example Mini", "uses")],
    };
    const { log } = mac({ kept: true, facts });
    const { user, here } = await dialogOf();
    await user.click(await here.findByRole("switch", { name: SWITCH }));
    expect(log).toEqual([]);
    await user.click(here.getByRole("button", { name: "Take it back from my other Macs" }));
    await waitFor(() => expect(log).toEqual(["press back", "app back"]));
    log.length = 0;
    await user.click(here.getByRole("button", { name: "Remove the kept key" }));
    await user.click(here.getByRole("button", { name: "Remove only here" }));
    await waitFor(() => expect(log).toEqual(["hz removes"]));
  });

  it("has no switch outside the Mac app and says where it is", async () => {
    mac({ kept: true, app: false });
    const { here } = await dialogOf();
    expect(await here.findByText(/open Settings, AI in the Heinzelmännchen app on this Mac/)).toBeInTheDocument();
    expect(here.queryByRole("switch", { name: SWITCH })).not.toBeInTheDocument();
  });

  it("says in a Mac app without iCloud Keychain that this app can't, not to open the app it is in", async () => {
    mac({ kept: true, app: false });
    vi.stubGlobal("heinzelDesktop", { clientFlavor: "native", clientOS: "macOS" });
    const { here } = await dialogOf();
    expect(await here.findByText(/This Mac app can't use iCloud Keychain/)).toBeInTheDocument();
    expect(here.queryByText(/open Settings, AI in the Heinzelmännchen app/)).not.toBeInTheDocument();
    expect(here.queryByRole("switch", { name: SWITCH })).not.toBeInTheDocument();
  });

  it("says why no key is shared where hz keeps its keys outside the login keychain, and still names the other Macs", async () => {
    mac({ kept: true, facts: { ...nobody, readable: false, copies: [copy("Example Air", "uses")] } });
    const { here } = await dialogOf();
    expect(await here.findByText(/hz keeps this Mac's keys outside your login keychain/)).toBeInTheDocument();
    expect(here.getByText(/Example Air: uses this key since today/)).toBeInTheDocument();
    expect(here.queryByRole("switch", { name: SWITCH })).not.toBeInTheDocument();
    expect(here.queryByRole("button", { name: "Use it here" })).not.toBeInTheDocument();
  });

  it("lets a key shared before that be taken back there", async () => {
    const { log } = mac({
      kept: true,
      facts: {
        ...nobody,
        readable: false,
        offer: offered({ mine: true, used: true, newer: false }),
        copies: [copy("Example Mini", "uses")],
      },
    });
    const { user, here } = await dialogOf();
    await user.click(await here.findByRole("switch", { name: SWITCH }));
    expect(here.getByText(/also the one where you first typed it/)).toBeInTheDocument();
    await user.click(here.getByRole("button", { name: "Take it back from my other Macs" }));
    await waitFor(() => expect(log).toEqual(["press back", "app back"]));
  });

  it.each([
    ["iCloud Keychain", "cloud", /iCloud Keychain didn't answer/],
    ["this Mac's keychain", "keychain", /macOS didn't say whether the key is in this Mac's keychain/],
  ])("says so when %s doesn't answer, and offers no switch", async (_, problem, words) => {
    mac({ kept: true, refuse: { facts: problem } });
    const { here } = await dialogOf();
    expect(await here.findByText(words)).toBeInTheDocument();
    expect(here.queryByRole("switch", { name: SWITCH })).not.toBeInTheDocument();
  });
});
