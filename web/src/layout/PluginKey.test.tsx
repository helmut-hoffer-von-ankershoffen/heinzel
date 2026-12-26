// A key is kept only at the limits its form shows: saved, in force, and not raised elsewhere (ADR 0202).
import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import type { SchemaAccessList, SchemaAccessOption } from "@/api/client";
import { config, shell } from "@/test/fixtures";
import { mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";

const usual = { all_month_max_usd: 20, session_max_usd: 10, message_max_usd: 1, jobs_day_max_usd: 1 };
type Name = keyof typeof usual;

const option: SchemaAccessOption = {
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
  key: "missing",
};
const list: SchemaAccessList = { selected: "claude-code", options: [option], uses: [] };

/** A server with these limits; `set` may refuse, be slow or have no effect. `log` has what was written, in order. */
function server({
  values = { ...usual },
  source = "user",
  set = (name: Name, value: number) => {
    values[name] = value;
    return undefined;
  },
  keep = () => undefined,
}: {
  values?: Record<Name, number>;
  source?: string;
  set?: (name: Name, value: number) => unknown;
  keep?: () => unknown;
} = {}) {
  const log: string[] = [];
  const kept: Record<Name, number>[] = [];
  mockApi({
    ...shell,
    "/api/system/config/show": () => ({
      ...config,
      settings: Object.entries(values).map(([key, value]) => ({
        ...config.settings[0],
        section: "heinzel",
        key,
        value,
        default: usual[key as Name],
        source,
      })),
    }),
    "/api/system/config/set": async (request: Request) => {
      const { key, value } = Object.fromEntries(new URL(request.url).searchParams);
      const refused = await set(String(key).replace("heinzel.", "") as Name, Number(value));
      log.push(`${key}=${value}${refused ? " refused" : ""}`);
      return refused ?? "config.toml";
    },
    "/api/ai/access/list": () => list,
    "/api/ai/access/set-plugin-key": () => {
      const refused = keep();
      log.push(refused ? "KEY refused" : "KEY");
      if (!refused) kept.push({ ...values });
      return refused ?? "kept";
    },
  });
  return { log, kept, values };
}

async function dialogOf() {
  const user = userEvent.setup();
  renderAt("/doctor?settings=ai");
  await user.click(await screen.findByRole("button", { name: "Set up Example bridge" }));
  const dialog = await screen.findByRole("dialog", { name: "Set up Example bridge" });
  const type = async (label: string, value: string) => {
    const field = within(dialog).getByLabelText(label);
    await user.clear(field);
    await user.type(field, value);
  };
  return { user, dialog, type };
}
const ALL = "All Heinzels together, a month";
const EACH = "Each Heinzel, a month";
const settle = () => new Promise((resolve) => setTimeout(resolve, 300));

describe("a key and its limits", () => {
  it("keeps no key when the second limit is refused, and says why", async () => {
    const { log } = server({
      set: (name) => (name === "session_max_usd" ? { status: 400, body: { error: "The disk is full" } } : undefined),
    });
    const { user, dialog, type } = await dialogOf();
    await type(ALL, "15");
    await type(EACH, "5");
    await user.type(within(dialog).getByLabelText("API key"), "sk-made-up");
    await user.click(within(dialog).getByRole("button", { name: "Keep this key" }));
    expect(await within(dialog).findByText("The disk is full")).toBeInTheDocument();
    await settle();
    expect(log).toEqual(["heinzel.all_month_max_usd=15", "heinzel.session_max_usd=5 refused"]);
  });

  it("keeps no key when a limit was saved and is not in force, because a file named by HZ_CONFIG holds it", async () => {
    const { log, kept } = server({
      values: { ...usual, all_month_max_usd: 500 },
      source: "explicit",
      set: () => undefined,
    });
    const { user, dialog, type } = await dialogOf();
    await within(dialog).findByLabelText(ALL);
    const field = within(dialog).getByLabelText(ALL) as HTMLInputElement;
    if (field.disabled) return; // it says that it can't be changed here
    await type(ALL, "20");
    await user.type(within(dialog).getByLabelText("API key"), "sk-made-up");
    await user.click(within(dialog).getByRole("button", { name: "Keep this key" }));
    await waitFor(() => expect(log.length).toBeGreaterThan(0));
    await settle();
    expect(kept).toEqual([]);
  });

  it("saves a limit that was typed though it looks unchanged: somebody raised it in the meantime", async () => {
    const { log, kept, values } = server();
    const { user, dialog, type } = await dialogOf();
    await within(dialog).findByLabelText(ALL);
    values.all_month_max_usd = 500; // `hz system config set` in a terminal, or the page on the phone
    await type(ALL, "20");
    await user.type(within(dialog).getByLabelText("API key"), "sk-made-up");
    await user.click(within(dialog).getByRole("button", { name: "Keep this key" }));
    await waitFor(() => expect(log).toContain("KEY"));
    expect(kept[0]?.all_month_max_usd).toBe(20);
  });

  it("keeps one key, after all limits, however often the form is sent while they are saved", async () => {
    const { log, kept } = server();
    const { user, dialog, type } = await dialogOf();
    await type(ALL, "15");
    await type(EACH, "5");
    await user.click(within(dialog).getByText(/^More limits/));
    await type("One answer", "2");
    await user.type(within(dialog).getByLabelText("API key"), "sk-made-up");
    const form = dialog.querySelector("form") as HTMLFormElement;
    const all = within(dialog).getByLabelText(ALL) as HTMLInputElement;
    let edits = 0;
    for (let turn = 0; turn < 400 && !log.includes("KEY"); turn += 1) {
      fireEvent.submit(form);
      if (turn > 0 && !all.disabled && log.length > 0 && edits === 0) {
        edits += 1; // a person who corrects a limit in a moment when the fields are open again
        fireEvent.change(all, { target: { value: "12" } });
      }
      await new Promise((resolve) => setTimeout(resolve, 0));
    }
    await settle();
    expect(log.filter((line) => line === "KEY")).toHaveLength(1);
    expect(kept[0]).toMatchObject({ all_month_max_usd: edits ? 12 : 15, session_max_usd: 5, message_max_usd: 2 });
  });

  it("blocks a limit that became too high because only the one above it was typed", async () => {
    const { log } = server();
    const { user, dialog, type } = await dialogOf();
    await type(ALL, "0,5");
    await user.type(within(dialog).getByLabelText("API key"), "sk-made-up");
    expect(within(dialog).getByRole("button", { name: "Keep this key" })).toBeDisabled();
    fireEvent.submit(dialog.querySelector("form") as HTMLFormElement);
    await settle();
    expect(log).toEqual([]);
  });

  it("keeps no key when somebody raised a limit nobody typed here, shows it, and keeps it at the next press", async () => {
    const { log, kept, values } = server();
    const { user, dialog } = await dialogOf();
    await user.type(within(dialog).getByLabelText("API key"), "sk-made-up");
    values.all_month_max_usd = 500;
    const press = () => user.click(within(dialog).getByRole("button", { name: "Keep this key" }));
    await press();
    expect(await within(dialog).findByRole("alert")).toHaveTextContent("something else has set them");
    expect(within(dialog).getByLabelText(ALL)).toHaveValue("500");
    expect(log).toEqual([]);
    await press();
    await waitFor(() => expect(log).toEqual(["KEY"]));
    expect(kept[0]?.all_month_max_usd).toBe(500);
    expect(within(dialog).queryByRole("alert")).not.toBeInTheDocument();
  });

  it("says where an amount is set that can't be changed here", async () => {
    server({ values: { ...usual, all_month_max_usd: 500 }, source: "explicit" });
    const { dialog } = await dialogOf();
    expect(await within(dialog).findByLabelText(ALL)).toBeDisabled();
    expect(within(dialog).getByText(/the file HZ_CONFIG names/)).toBeInTheDocument();
  });

  it("keeps no key when the limits can't be read again", async () => {
    const { log } = server();
    const { user, dialog } = await dialogOf();
    await user.type(within(dialog).getByLabelText("API key"), "sk-made-up");
    mockApi({ "/api/system/config/show": () => ({ status: 500, body: { error: "The disk is broken" } }) });
    await user.click(within(dialog).getByRole("button", { name: "Keep this key" }));
    expect(await within(dialog).findByRole("alert")).toHaveTextContent("The disk is broken");
    expect(log).toEqual([]);
  });

  it("takes no key while it can't show the limits", async () => {
    const { log } = server({ values: {} as Record<Name, number> });
    const { user, dialog } = await dialogOf();
    await user.type(within(dialog).getByLabelText("API key"), "sk-made-up{Enter}");
    expect(within(dialog).getByRole("button", { name: "Keep this key" })).toBeDisabled();
    await settle();
    expect(log).toEqual([]);
  });

  it("takes nothing more from the form while a limit is being saved", async () => {
    let go = () => undefined as undefined;
    const { log } = server({
      set: () =>
        new Promise((resolve) => {
          go = () => void resolve(undefined) as undefined;
        }),
    });
    const { user, dialog, type } = await dialogOf();
    await type(EACH, "5");
    await user.type(within(dialog).getByLabelText("API key"), "sk-made-up");
    await user.click(within(dialog).getByRole("button", { name: "Keep this key" }));
    await waitFor(() => expect(within(dialog).getByLabelText("API key")).toBeDisabled());
    expect(within(dialog).getByLabelText(ALL)).toBeDisabled();
    expect(within(dialog).getByRole("button", { name: "Keep this key" })).toBeDisabled();
    expect(log).toEqual([]);
    go();
    await waitFor(() => expect(within(dialog).getByLabelText(ALL)).toBeEnabled());
  });

  it("says what stops this press, not what stopped the one before it", async () => {
    let locked = true;
    const { log, values } = server({
      keep: () => (locked ? { status: 400, body: { error: "The keychain is locked" } } : undefined),
    });
    const { user, dialog } = await dialogOf();
    const keep = within(dialog).getByRole("button", { name: "Keep this key" });
    await user.type(within(dialog).getByLabelText("API key"), "sk-made-up");
    await user.click(keep);
    expect(await within(dialog).findByRole("alert")).toHaveTextContent("The keychain is locked");
    await user.type(within(dialog).getByLabelText("API key"), "-2");
    expect(within(dialog).queryByRole("alert")).not.toBeInTheDocument();
    locked = false;
    values.all_month_max_usd = 500;
    await user.click(keep);
    await waitFor(() =>
      expect(within(dialog).getByRole("alert")).toHaveTextContent(/These are the limits in force: something else/),
    );
    expect(within(dialog).queryByText("The keychain is locked")).not.toBeInTheDocument();
    expect(log).toEqual(["KEY refused"]);
  });
});
