// @vitest-environment-options {"url":"http://127.0.0.1:34123"}
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { SchemaAccessList, SchemaAccessOption } from "@/api/client";
import { config, shell } from "@/test/fixtures";
import { expectAccessible, mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";
import { plainModelName } from "./AiAccessSetting";

// The restart itself is the lifecycle controller's, tested on its own: here it runs the install and tells its phases.
vi.mock("@/features/runtime/lifecycle/controller", async (importOriginal) => ({
  ...(await importOriginal<object>()),
  restartAndApply: async (
    request: { preserve?: (signal: AbortSignal) => Promise<boolean | undefined> },
    options: { onPhase?: (phase: string) => void },
  ) => {
    options.onPhase?.("preserving");
    const restartRequired = await request.preserve?.(new AbortController().signal);
    if (restartRequired === false) return { instance: "before", version: "0.0.0", restartable: true };
    options.onPhase?.("restarting");
    options.onPhase?.("reconnecting");
    options.onPhase?.("applied");
    return { instance: "after", version: "0.0.0", restartable: true };
  },
}));

function option(name: string, fields: Partial<SchemaAccessOption> = {}): SchemaAccessOption {
  return {
    name,
    title: name === "claude-code" ? "Claude Code" : "Acme AI",
    summary: `${name} for tests`,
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
    goes_to: "",
    setup: null,
    client: null,
    core_engine: false,
    heinzels: false,
    limits: false,
    ...fields,
  };
}

function listing(selected: string): SchemaAccessList {
  return {
    selected,
    options: [
      option("claude-code", { in_use: selected === "claude-code" }),
      option("gateway", { in_use: selected === "gateway", status: "not tested" }),
      option("pydantic-ai", {
        title: "Model API",
        status: "needs setup",
        needs: "Add a model and API key",
        setup: "model",
        detail: "no model is configured",
        fix: "hz system config set ai.access.model",
        suggested: ["anthropic:claude-opus-5-5", "openai:gpt-5"],
      }),
      option("chatgpt", {
        title: "ChatGPT plan",
        status: "needs setup",
        needs: "Add the OpenAI client",
        setup: "client",
        client: "openai",
        fix: "uv tool install --reinstall 'heinzel[openai]'",
      }),
    ],
    uses: [],
    note: null,
    next: [],
  };
}

function chatGptListing(signedIn = false): SchemaAccessList {
  return {
    ...listing("claude-code"),
    options: [
      option("chatgpt", {
        title: "ChatGPT plan",
        status: signedIn ? "signed in" : "not signed in",
        needs: signedIn ? "" : "Sign in to ChatGPT plan",
        setup: signedIn ? null : "sign-in",
        fix: signedIn ? "" : "hz ai access login",
      }),
    ],
  };
}

/** The API with an AI access list that follows `hz ai access use` and answers `hz ai access test`. */
function accessApi(restartRequired = true, extra: Record<string, unknown> = {}) {
  let selected = "claude-code";
  return mockApi({
    ...shell,
    ...extra,
    get "/api/ai/access/list"() {
      return listing(selected);
    },
    get "/api/ai/access/use"() {
      selected = "gateway";
      return listing(selected);
    },
    "/api/system/config/set": "config.toml",
    "/api/ai/access/key": { stored: false },
    "/api/ai/access/set-key": { stored: true },
    "/api/system/plugin/add-extra": { extra: "openai", done: restartRequired, restart_required: restartRequired },
    "/api/ai/access/test": {
      name: "gateway",
      ok: true,
      detail: "pong",
      fix: "",
      model: null,
      cost_usd: null,
      duration_seconds: 0.1,
    },
  });
}

describe("AI access", () => {
  it("is one choice next to the theme: every option with its status and the one in use", async () => {
    const { calls } = accessApi();
    const user = userEvent.setup();
    const { container } = renderAt("/doctor?settings=ai");
    const group = await screen.findByRole("radiogroup", { name: "AI access" });
    const claude = await within(group).findByRole("radio", { name: /Claude Code/ });
    expect(claude).toHaveAttribute("aria-checked", "true");
    expect(claude).toHaveTextContent("In use");
    expect(within(group).getByRole("radio", { name: /Model API/ })).toBeDisabled();
    expect(within(group).getByRole("radio", { name: /Model API/ })).toHaveTextContent(
      "Needs setup: Add a model and API key",
    );
    await user.click(within(group).getByRole("radio", { name: /Acme AI/ }));
    await waitFor(() =>
      expect(within(group).getByRole("radio", { name: /Acme AI/ })).toHaveAttribute("aria-checked", "true"),
    );
    const use = calls.find((call) => call.url.includes("/ai/access/use"));
    expect(new URL(use?.url ?? "").searchParams.get("name")).toBe("gateway");
    await expectAccessible(container);
  });

  it("tests an option only when asked, and shows what it answered", async () => {
    const { calls } = accessApi();
    const user = userEvent.setup();
    renderAt("/doctor?settings=ai");
    await screen.findByRole("radiogroup", { name: "AI access" });
    expect(calls.some((call) => call.url.includes("/ai/access/test"))).toBe(false);
    await user.click(await screen.findByRole("button", { name: "Test Acme AI; this may cost a little" }));
    expect(await screen.findByText("Answered: pong")).toBeInTheDocument();
    const test = calls.find((call) => call.url.includes("/ai/access/test"));
    expect(new URL(test?.url ?? "").searchParams.get("name")).toBe("gateway");
  });

  it("never shows a command outside a card's Details, nor asks for a restart", async () => {
    accessApi();
    const { container } = renderAt("/doctor?settings=ai");
    await screen.findByRole("radio", { name: /Model API/ });
    const commands = /\bhz (system|ai|ui) |uv tool|restart/;
    for (const card of container.querySelectorAll("[data-option]")) {
      const outside = card.cloneNode(true) as HTMLElement;
      for (const details of outside.querySelectorAll("details")) details.remove();
      expect(outside.textContent ?? "").not.toMatch(commands);
    }
    const model = container.querySelector('[data-option="pydantic-ai"] details');
    expect(model?.textContent).toContain("hz system config set ai.access.model");
    expect(container.textContent).not.toMatch(/restart `?hz ui serve/);
    expect(model?.closest("[data-option]")?.textContent).toContain("It doesn't say who gets what you write");
  });

  it("keeps the key a plugin's option takes, says so, and removes it again", async () => {
    let kept = false;
    const bridge = () =>
      option("bridge", {
        title: "Example bridge",
        status: kept ? "signed in" : "not signed in",
        needs: kept ? "" : "Add an API key",
        goes_to: "Example Inc",
        key: kept ? "kept" : "missing",
        setup: "plugin-model",
        models: ["bridge-fast"],
        model: "bridge-fast",
      });
    const { calls } = mockApi({
      ...shell,
      "/api/ai/access/list": () => ({ ...listing("claude-code"), options: [bridge()] }),
      "/api/ai/access/set-plugin-key": () => {
        kept = true;
        return { stored: true };
      },
      "/api/ai/access/remove-plugin-key": () => {
        kept = false;
        return { stored: false };
      },
    });
    const user = userEvent.setup();
    renderAt("/doctor?settings=ai");
    expect(await screen.findByText("Not signed in: Add an API key")).toBeInTheDocument();
    // Who reads along stands there before the choice, and again before the key.
    const reads = "What you write and what your Heinzels read goes to Example Inc.";
    expect(screen.getByText(reads)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Set up Example bridge" }));
    const dialog = await screen.findByRole("dialog", { name: "Set up Example bridge" });
    expect(within(dialog).getByText(reads)).toBeInTheDocument();
    const field = within(dialog).getByLabelText("API key");
    expect(field).toHaveAttribute("type", "password");
    expect(within(dialog).getByRole("button", { name: "Keep this key" })).toBeDisabled();
    await user.type(field, "sk-fixture-typed");
    await user.click(within(dialog).getByRole("button", { name: "Keep this key" }));
    expect(await within(dialog).findByText("A key is kept in your keychain.")).toBeInTheDocument();
    expect(field).toHaveValue("");
    const set = calls.find((call) => call.url.includes("/ai/access/set-plugin-key"));
    expect(await set?.clone().json()).toEqual({ option: "bridge", value: "sk-fixture-typed" });
    expect(calls.filter((call) => call.url.includes("sk-fixture"))).toEqual([]);
    expect(within(dialog).getByRole("radio", { name: "bridge-fast" })).toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: "Remove the kept key" }));
    expect(await within(dialog).findByText(/Your API key goes in your keychain/)).toBeInTheDocument();
  });

  it("has all four limits beside the key, and saves them before the key", async () => {
    let kept = false;
    const usd: Record<string, number> = {
      all_month_max_usd: 20,
      session_max_usd: 10,
      message_max_usd: 1,
      jobs_day_max_usd: 1,
    };
    const { calls } = mockApi({
      ...shell,
      "/api/system/config/show": () => ({
        ...config,
        settings: Object.entries(usd).map(([key, value]) => ({
          ...config.settings[0],
          section: "heinzel",
          key,
          value,
          default: value,
          source: "default",
        })),
      }),
      "/api/system/config/set": (request: Request) => {
        const { key, value } = Object.fromEntries(new URL(request.url).searchParams);
        usd[String(key).replace("heinzel.", "")] = Number(value);
        return "config.toml";
      },
      "/api/ai/access/list": () => ({
        ...listing("claude-code"),
        options: [
          option("bridge", {
            title: "Example bridge",
            key: kept ? "kept" : "missing",
            limits: true,
            setup: "plugin-model",
            models: ["bridge-fast"],
          }),
        ],
      }),
      "/api/ai/access/set-plugin-key": () => {
        kept = true;
        return { stored: true };
      },
    });
    const user = userEvent.setup();
    renderAt("/doctor?settings=ai");
    await user.click(await screen.findByRole("button", { name: "Set up Example bridge" }));
    const dialog = await screen.findByRole("dialog", { name: "Set up Example bridge" });
    const limits = await within(dialog).findByRole("group", {
      name: "The most it may cost, in US dollars",
    });
    // What all of them may cost stands first, then what one may; the other two are folded away.
    const values = () =>
      within(limits)
        .getAllByRole("textbox", { hidden: true })
        .map((field) => (field as HTMLInputElement).value);
    expect(values()).toEqual(["20", "10", "1", "1"]);
    const all = within(limits).getByLabelText("All Heinzels together, a month");
    const each = within(limits).getByLabelText("Each Heinzel, a month");
    const fold = limits.querySelector("details");
    expect(fold).not.toHaveAttribute("open");
    await user.click(within(limits).getByText("More limits: $1 an answer, $1 a day for a Heinzel's jobs"));
    expect(fold).toHaveAttribute("open");
    const one = within(limits).getByLabelText("One answer");
    const day = within(limits).getByLabelText("Each Heinzel's jobs, a day");
    expect(
      within(limits).getByText(/ask for nothing more until next month, or until you raise it here/),
    ).toBeInTheDocument();
    expect(
      within(limits).getByText(/no job starts by itself until tomorrow; one that has begun is finished/),
    ).toBeVisible();
    expect(within(limits).getByText(/Another one with the same key counts for itself/)).toHaveTextContent(
      "A test isn't counted, nor is a contract file",
    );
    const keep = within(dialog).getByRole("button", { name: "Keep this key" });
    const write = async (field: HTMLElement, value: string) => {
      await user.clear(field);
      if (value) await user.type(field, value);
    };
    await user.type(within(dialog).getByLabelText("API key"), "sk-fixture-typed");
    expect(keep).toBeEnabled();
    await write(all, "");
    expect(within(dialog).getByText("Give an amount above zero, such as 20.")).toBeInTheDocument();
    expect(keep).toBeDisabled();
    await write(all, "150");
    await write(each, "120");
    await write(one, "2.5");
    await write(day, "4");
    await user.click(keep);
    expect(await within(dialog).findByText("A key is kept in your keychain.")).toBeInTheDocument();
    expect(values()).toEqual(["150", "120", "2.5", "4"]);
    expect(within(limits).getByText("More limits: $2.50 an answer, $4 a day for a Heinzel's jobs")).toBeInTheDocument();
    const sent = calls.filter((call) => /config\/set|set-plugin-key/.test(call.url)).map((call) => new URL(call.url));
    expect(sent.map((url) => url.searchParams.get("key") ?? url.pathname)).toEqual([
      "heinzel.all_month_max_usd",
      "heinzel.session_max_usd",
      "heinzel.message_max_usd",
      "heinzel.jobs_day_max_usd",
      "/api/ai/access/set-plugin-key",
    ]);
    expect(sent.slice(0, 4).map((url) => url.searchParams.get("value"))).toEqual(["150", "120", "2.5", "4"]);
    await write(all, "180");
    expect(within(dialog).getByRole("button", { name: "Save" })).toBeEnabled();
  });

  it("says which limit is higher than the one it lies within, and keeps no key until it is right", async () => {
    const usd = { all_month_max_usd: 20, session_max_usd: 10, message_max_usd: 1, jobs_day_max_usd: 1 };
    mockApi({
      ...shell,
      "/api/system/config/show": () => ({
        ...config,
        settings: Object.entries(usd).map(([key, value]) => ({
          ...config.settings[0],
          section: "heinzel",
          key,
          value,
          default: value,
          source: "default",
        })),
      }),
      "/api/ai/access/list": () => ({
        ...listing("claude-code"),
        options: [option("bridge", { title: "Example bridge", key: "missing", limits: true, setup: "plugin-model" })],
      }),
    });
    const user = userEvent.setup();
    renderAt("/doctor?settings=ai");
    await user.click(await screen.findByRole("button", { name: "Set up Example bridge" }));
    const dialog = await screen.findByRole("dialog", { name: "Set up Example bridge" });
    await within(dialog).findByLabelText("All Heinzels together, a month");
    await user.type(within(dialog).getByLabelText("API key"), "sk-fixture-typed");
    const keep = within(dialog).getByRole("button", { name: "Keep this key" });
    const each = within(dialog).getByLabelText("Each Heinzel, a month");
    for (const [label, value, usual, words] of [
      ["Each Heinzel, a month", "21", "10", "Each Heinzel can't have a higher limit than all Heinzels together."],
      [
        "All Heinzels together, a month",
        "9",
        "20",
        "Each Heinzel can't have a higher limit than all Heinzels together.",
      ],
      ["One answer", "11", "1", "One answer can't have a higher limit than each Heinzel has for a month."],
      [
        "Each Heinzel's jobs, a day",
        "11",
        "1",
        "A day of jobs can't have a higher limit than each Heinzel has for a month.",
      ],
    ] as const) {
      const field = within(dialog).getByLabelText(label);
      await user.clear(field);
      await user.type(field, value);
      expect(within(dialog).getByText(words)).toBeInTheDocument();
      expect(keep).toBeDisabled();
      await user.clear(field);
      await user.type(field, usual);
      expect(within(dialog).queryByText(words)).not.toBeInTheDocument();
      expect(keep).toBeEnabled();
    }
    // A folded one that is wrong because of what was typed above it shows itself.
    await user.clear(each);
    await user.type(each, "0.5");
    expect(dialog.querySelector("details[data-more-limits]")).toHaveAttribute("open");
    expect(within(dialog).getByLabelText("One answer")).toBeInvalid();
  });

  it("says how to sign in to a plugin's option that takes no key", async () => {
    mockApi({
      ...shell,
      "/api/ai/access/list": {
        ...listing("claude-code"),
        options: [
          option("bridge", {
            title: "Example bridge",
            status: "not signed in",
            needs: "Sign in to Example bridge",
            fix: "bridge login",
            setup: "plugin-model",
            models: ["bridge-fast"],
          }),
        ],
      },
    });
    const user = userEvent.setup();
    renderAt("/doctor?settings=ai");
    await user.click(await screen.findByRole("button", { name: "Set up Example bridge" }));
    const dialog = await screen.findByRole("dialog", { name: "Set up Example bridge" });
    expect(within(dialog).getByText(/Sign in to Example bridge in your browser/)).toBeInTheDocument();
    expect(within(dialog).queryByLabelText("API key")).not.toBeInTheDocument();
  });

  it("lets a plugin's own models be picked, an unavailable one marked but pickable (ADR 0159)", async () => {
    const bridge = option("bridge", {
      title: "Example bridge",
      in_use: true,
      status: "not tested",
      setup: "plugin-model",
      core_engine: true,
      models: ["bridge-fast", "bridge-slow", "bridge-retired"],
      model_titles: { "bridge-fast": "Bridge Fast 2" },
      unavailable_models: ["bridge-retired"],
      model: "bridge-fast",
    });
    const { calls } = mockApi({
      ...shell,
      "/api/ai/access/list": { selected: "bridge", options: [option("claude-code"), bridge], uses: [], next: [] },
      "/api/system/config/set": "config.toml",
    });
    const user = userEvent.setup();
    renderAt("/doctor?settings=ai");
    await user.click(await screen.findByRole("button", { name: "Pick a model of Example bridge" }));
    const dialog = await screen.findByRole("dialog", { name: "Pick a model of Example bridge" });
    expect(within(dialog).getByRole("radio", { name: "Bridge Fast 2" })).toHaveAttribute("aria-checked", "true");
    const retired = within(dialog).getByRole("radio", { name: /^bridge-retired/ });
    expect(retired).toHaveTextContent("unavailable");
    expect(within(dialog).getByText(/didn't answer when Example bridge or a test last checked/)).toBeVisible();
    expect(retired).toBeEnabled();
    await user.click(within(dialog).getByRole("radio", { name: "bridge-slow" }));
    expect(await within(dialog).findByText("Saved. Test it to see it answer.")).toBeInTheDocument();
    const set = calls.find((call) => call.url.includes("/system/config/set"));
    expect(new URL(set?.url ?? "").searchParams.get("key")).toBe("ai.access.plugin_model");
    expect(new URL(set?.url ?? "").searchParams.get("value")).toBe("bridge-slow");
  });

  it("checks every model of a plugin only after a cost confirmation, with progress, and marks the silent ones", async () => {
    let tested = false;
    let finish = () => {};
    const report = {
      name: "bridge",
      ok: true,
      detail: "1 of 2 models answered; 1 marked unavailable until a test answers; 1 skipped",
      input_tokens: 12,
      output_tokens: 2,
      models: [
        { model: "bridge-fast", outcome: "answered", detail: "OK", duration_seconds: 0.4 },
        { model: "bridge-slow", outcome: "unanswered", detail: "no answer within 15s", duration_seconds: 15 },
        { model: "bridge-retired", outcome: "skipped", detail: "", duration_seconds: 0 },
      ],
      untested: [],
    };
    const bridge = () =>
      option("bridge", {
        title: "Example bridge",
        in_use: true,
        status: "tested",
        setup: "plugin-model",
        core_engine: true,
        models: ["bridge-fast", "bridge-slow", "bridge-retired"],
        unavailable_models: tested ? ["bridge-slow", "bridge-retired"] : ["bridge-retired"],
        model: "bridge-fast",
      });
    const { calls } = mockApi({
      ...shell,
      "/api/ai/access/list": () => ({
        selected: "bridge",
        options: [option("claude-code"), bridge()],
        uses: [],
        next: [],
      }),
      "/api/stream/ai/access/test": () => {
        tested = true;
        return new Response(
          new ReadableStream({
            start(controller) {
              const send = (kind: string, data: object) =>
                controller.enqueue(new TextEncoder().encode(`event: ${kind}\ndata: ${JSON.stringify(data)}\n\n`));
              send("task", { text: "Testing bridge-slow (2/3)" });
              finish = () => {
                send("result", { data: report });
                controller.close();
              };
            },
          }),
          { headers: { "Content-Type": "text/event-stream" } },
        );
      },
    });
    const user = userEvent.setup();
    const { container } = renderAt("/doctor?settings=ai");
    await user.click(await screen.findByRole("button", { name: "Pick a model of Example bridge" }));
    const dialog = await screen.findByRole("dialog", { name: "Pick a model of Example bridge" });
    expect(within(dialog).getByRole("radio", { name: "bridge-slow" })).not.toHaveTextContent("unavailable");
    expect(calls.some((call) => call.url.includes("/ai/access/test"))).toBe(false);
    await user.click(within(dialog).getByRole("button", { name: "Check every model" }));
    expect(within(dialog).getByText(/Heinzel asks each of 3 models one tiny question/)).toBeInTheDocument();
    expect(calls.some((call) => call.url.includes("/ai/access/test"))).toBe(false);
    await user.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(within(dialog).queryByText(/Heinzel asks each of 3 models/)).not.toBeInTheDocument();
    expect(calls.some((call) => call.url.includes("/ai/access/test"))).toBe(false);
    await user.click(within(dialog).getByRole("button", { name: "Check every model" }));
    await user.click(within(dialog).getByRole("button", { name: "Check them" }));
    expect(await within(dialog).findByText("Testing bridge-slow (2/3)")).toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: "Checking each model…" })).toBeDisabled();
    finish();
    expect(
      await within(dialog).findByText(
        "1 of 2 models answered; 1 marked unavailable until a test answers; 1 skipped; 14 tokens",
      ),
    ).toBeInTheDocument();
    const test = calls.find((call) => call.url.includes("/ai/access/test"));
    expect(new URL(test?.url ?? "").searchParams.get("all")).toBe("true");
    expect(new URL(test?.url ?? "").searchParams.get("name")).toBe("bridge");
    expect(dialog.querySelector('[data-model-test="bridge-slow"]')).toHaveTextContent("didn't answer");
    const picker = () => screen.getByRole("dialog", { name: "Pick a model of Example bridge" });
    await waitFor(() =>
      expect(within(picker()).getByRole("radio", { name: /^bridge-slow/ })).toHaveTextContent("unavailable"),
    );
    expect(within(picker()).getByRole("radio", { name: /^bridge-slow/ })).toBeEnabled();
    await expectAccessible(container);
  });

  it("offers the models the server suggests, newest first, and still saves a typed one", async () => {
    const { calls } = accessApi();
    const user = userEvent.setup();
    renderAt("/doctor?settings=ai");
    await user.click(await screen.findByRole("button", { name: "Set up Model API" }));
    const dialog = await screen.findByRole("dialog", { name: "Set up Model API" });
    const field = within(dialog).getByLabelText("Model");
    expect(field).toHaveAttribute("placeholder", "anthropic:claude-opus-5-5");
    const list = dialog.querySelector(`datalist#${CSS.escape(field.getAttribute("list") ?? "")}`);
    expect([...(list?.querySelectorAll("option") ?? [])].map((entry) => entry.value)).toEqual([
      "anthropic:claude-opus-5-5",
      "openai:gpt-5",
    ]);
    expect([...(list?.querySelectorAll("option") ?? [])].map((entry) => entry.getAttribute("label"))).toEqual([
      "Claude Opus 5.5",
      "GPT-5",
    ]);
    expect(plainModelName("anthropic:claude-sonnet-4-5-20250929")).toBe("Claude Sonnet 4.5 (20250929)");
    expect(plainModelName("openai:gpt-5-mini")).toBe("GPT-5 mini");
    expect(plainModelName("team/llama3.1:8b")).toBeUndefined();
    await user.type(field, "openai:my-own-model");
    await user.click(within(dialog).getByRole("button", { name: "Save" }));
    await within(dialog).findByText("Saved. Test it to see it answer.");
    const set = calls.find((call) => call.url.includes("/system/config/set"));
    expect(new URL(set?.url ?? "").searchParams.get("value")).toBe("openai:my-own-model");
  });

  it("starts the model field from the stored model, even one not suggested, and saves nothing unchanged", async () => {
    const model = {
      section: "ai.access",
      key: "model",
      value: "vendor:not-suggested",
      default: null,
      source: "user",
      env: "HZ_AI_ACCESS__MODEL",
      description: "The model Pydantic AI uses.",
    };
    const { calls } = accessApi(true, {
      "/api/system/config/show": { ...config, settings: [...config.settings, model] },
    });
    const user = userEvent.setup();
    renderAt("/doctor?settings=ai");
    await user.click(await screen.findByRole("button", { name: "Set up Model API" }));
    const dialog = await screen.findByRole("dialog", { name: "Set up Model API" });
    await waitFor(() => expect(within(dialog).getByLabelText("Model")).toHaveValue("vendor:not-suggested"));
    expect(within(dialog).getByRole("button", { name: "Save" })).toBeDisabled();
    expect(calls.some((call) => call.url.includes("/system/config/set"))).toBe(false);
  });

  it("saves the Model API setup and tests it without a restart", async () => {
    const { calls } = accessApi();
    const user = userEvent.setup();
    renderAt("/doctor?settings=ai");
    await user.click(await screen.findByRole("button", { name: "Set up Model API" }));
    const dialog = await screen.findByRole("dialog", { name: "Set up Model API" });
    await user.type(within(dialog).getByLabelText("Model"), "anthropic:claude-sonnet-4-5");
    await user.click(within(dialog).getByRole("button", { name: "Save" }));
    expect(await within(dialog).findByText("Saved. Test it to see it answer.")).toBeInTheDocument();
    const set = calls.find((call) => call.url.includes("/system/config/set"));
    expect(new URL(set?.url ?? "").searchParams.get("key")).toBe("ai.access.model");
    expect(new URL(set?.url ?? "").searchParams.get("value")).toBe("anthropic:claude-sonnet-4-5");
    expect(within(dialog).getByText(/apply to the next test without a restart/)).toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: "Test" }));
    expect(await within(dialog).findByText("Answered: pong")).toBeInTheDocument();
    expect(calls.some((call) => call.url.includes("/ai/access/test"))).toBe(true);
  });

  it("keeps a typed API key only in the request body, then clears it from the page", async () => {
    const { calls } = accessApi();
    const user = userEvent.setup();
    renderAt("/doctor?settings=ai");
    await user.click(await screen.findByRole("button", { name: "Set up Model API" }));
    const dialog = await screen.findByRole("dialog", { name: "Set up Model API" });
    const field = within(dialog).getByLabelText("API key");
    expect(field).toHaveAttribute("type", "password");
    expect(field).toHaveValue("");
    await user.type(field, "sk-fixture-typed");
    await user.click(within(dialog).getByRole("button", { name: "Save" }));
    expect(await within(dialog).findByText("Saved. Test it to see it answer.")).toBeInTheDocument();
    const set = calls.find((call) => call.url.includes("/ai/access/set-key"));
    expect(set?.url).not.toContain("sk-fixture-typed");
    expect(await set?.clone().json()).toEqual({ value: "sk-fixture-typed" });
    expect(field).toHaveValue("");
    expect(calls.filter((call) => call.url.includes("sk-fixture"))).toEqual([]);
    await user.click(within(dialog).getByRole("button", { name: "Test" }));
    expect(await within(dialog).findByText("Answered: pong")).toBeInTheDocument();
  });

  it("does not report an empty setup as saved, or test edits that have not been saved", async () => {
    const { calls } = accessApi();
    const user = userEvent.setup();
    renderAt("/doctor?settings=ai");
    await user.click(await screen.findByRole("button", { name: "Set up Model API" }));
    const dialog = await screen.findByRole("dialog", { name: "Set up Model API" });
    expect(within(dialog).getByRole("button", { name: "Save" })).toBeDisabled();
    expect(within(dialog).getByRole("button", { name: "Test" })).toBeDisabled();
    await user.type(within(dialog).getByLabelText("Model"), "openai:example");
    await user.click(within(dialog).getByRole("button", { name: "Save" }));
    expect(await within(dialog).findByText("Saved. Test it to see it answer.")).toBeInTheDocument();
    await user.type(within(dialog).getByLabelText("Model"), "-changed");
    expect(within(dialog).queryByText("Saved. Test it to see it answer.")).not.toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: "Test" })).toBeDisabled();
    expect(calls.filter((call) => call.url.includes("/system/config/set"))).toHaveLength(1);
  });

  it("shows a failed access-test request instead of silently losing it", async () => {
    mockApi({
      ...shell,
      "/api/ai/access/list": listing("claude-code"),
      "/api/ai/access/test": { status: 503, body: { error: "Provider is unavailable" } },
    });
    const user = userEvent.setup();
    renderAt("/doctor?settings=ai");
    await user.click(await screen.findByRole("button", { name: "Test Claude Code; this may cost a little" }));
    const dialog = screen.getByRole("dialog", { name: "Settings" });
    expect(await within(dialog).findByRole("alert")).toHaveTextContent("Provider is unavailable");
  });

  it("keeps the saved plugin model selected when saving another model fails", async () => {
    mockApi({
      ...shell,
      "/api/ai/access/list": {
        ...listing("bridge"),
        options: [
          option("bridge", {
            title: "Bridge",
            setup: "plugin-model",
            model: "first",
            models: ["first", "second"],
          }),
        ],
      },
      "/api/system/config/set": { status: 400, body: { error: "Model could not be saved" } },
    });
    const user = userEvent.setup();
    renderAt("/doctor?settings=ai");
    await user.click(await screen.findByRole("button", { name: "Pick a model of Bridge" }));
    await user.click(await screen.findByRole("radio", { name: "second" }));
    expect(await screen.findByText("Model could not be saved")).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: "first" })).toHaveAttribute("aria-checked", "true");
    expect(screen.getByRole("radio", { name: "second" })).toHaveAttribute("aria-checked", "false");
  });

  it("adds a missing client of hz itself with a confirm, then restarts, with no command to type", async () => {
    const { calls } = accessApi();
    const user = userEvent.setup();
    renderAt("/doctor?settings=ai");
    await user.click(await screen.findByRole("button", { name: "Set up ChatGPT plan" }));
    const dialog = await screen.findByRole("dialog", { name: "Set up ChatGPT plan" });
    expect(dialog).toHaveAttribute("data-operation", "/system/plugin/add-extra");
    expect(dialog).toHaveTextContent("hz installs it, then restarts to load it.");
    expect(dialog).not.toHaveTextContent(/uv tool|hz system/);
    expect(calls.some((call) => call.url.includes("/add-extra"))).toBe(false);
    await user.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(calls.some((call) => call.url.includes("/add-extra"))).toBe(false);
    await user.click(await screen.findByRole("button", { name: "Set up ChatGPT plan" }));
    const confirmation = await screen.findByRole("dialog", { name: "Set up ChatGPT plan" });
    await user.click(within(confirmation).getByRole("button", { name: "Add and restart" }));
    expect(await screen.findByRole("dialog", { name: "Applied" })).toBe(confirmation);
    const add = calls.find((call) => call.url.includes("/system/plugin/add-extra"));
    expect(new URL(add?.url ?? "").searchParams.get("extra")).toBe("openai");
  });

  it("finishes when a concurrent installation already added the client", async () => {
    accessApi(false);
    const user = userEvent.setup();
    renderAt("/doctor?settings=ai");
    await user.click(await screen.findByRole("button", { name: "Set up ChatGPT plan" }));
    const dialog = await screen.findByRole("dialog", { name: "Set up ChatGPT plan" });
    await user.click(within(dialog).getByRole("button", { name: "Add and restart" }));
    expect(await screen.findByRole("dialog", { name: "Applied" })).toBe(dialog);
    expect(within(dialog).getByRole("button", { name: "Done" })).toBeEnabled();
  });

  it("requires receipt recovery and fresh consent before another install can run", async () => {
    const { calls } = accessApi();
    const user = userEvent.setup();
    sessionStorage.setItem("hz.ai-client-install-pending.v1", "pending");
    renderAt("/doctor?settings=ai");
    await user.click(await screen.findByRole("button", { name: "Set up ChatGPT plan" }));
    const dialog = await screen.findByRole("dialog", { name: "Adding the client for ChatGPT plan" });
    expect(dialog).toHaveTextContent("The server cannot confirm how this installation ended.");
    expect(within(dialog).queryByRole("button", { name: "Try again" })).toBeNull();
    expect(within(dialog).queryByRole("button", { name: "Add and restart" })).toBeNull();
    await user.click(within(dialog).getByRole("button", { name: "Resolve after checking" }));
    await user.click(within(dialog).getByRole("button", { name: "I checked; clear this tab's receipt" }));
    expect(await screen.findByRole("dialog", { name: "Set up ChatGPT plan" })).toBe(dialog);
    expect(calls.filter((call) => call.url.includes("/add-extra"))).toHaveLength(0);
    await user.click(within(dialog).getByRole("button", { name: "Add and restart" }));
    expect(await screen.findByRole("dialog", { name: "Applied" })).toBe(dialog);
    expect(calls.filter((call) => call.url.includes("/add-extra"))).toHaveLength(1);
  });

  it("leaves a sign-in to the person's browser: the command only in Details, and Check again", async () => {
    const { calls } = mockApi({
      ...shell,
      "/api/ai/access/list": chatGptListing(),
    });
    const user = userEvent.setup();
    renderAt("/doctor?settings=ai");
    await user.click(await screen.findByRole("button", { name: "Set up ChatGPT plan" }));
    const dialog = await screen.findByRole("dialog", { name: "Set up ChatGPT plan" });
    const outside = dialog.cloneNode(true) as HTMLElement;
    for (const details of outside.querySelectorAll("details")) details.remove();
    expect(outside.textContent).not.toContain("hz ai access login");
    expect(dialog.querySelector("details")).toHaveTextContent("hz ai access login");
    const before = calls.filter((call) => call.url.includes("/ai/access/list")).length;
    await user.click(within(dialog).getByRole("button", { name: "Check again" }));
    await waitFor(() =>
      expect(calls.filter((call) => call.url.includes("/ai/access/list")).length).toBeGreaterThan(before),
    );
  });

  it("starts the local sign-in only on a click and uses the server's result", async () => {
    let signedIn = false;
    const { calls } = mockApi({
      ...shell,
      "/api/ai/access/list": () => chatGptListing(signedIn),
      "/api/ai/access/chatgpt-sign-in": () => {
        signedIn = true;
        return { outcome: "connected" };
      },
    });
    const user = userEvent.setup();
    renderAt("/doctor?settings=ai");
    await user.click(await screen.findByRole("button", { name: "Set up ChatGPT plan" }));
    const dialog = await screen.findByRole("dialog", { name: "Set up ChatGPT plan" });
    expect(calls.some((call) => call.url.endsWith("chatgpt-sign-in"))).toBe(false);
    await user.click(within(dialog).getByRole("button", { name: "Continue with ChatGPT" }));
    expect(await within(dialog).findByText("Your ChatGPT plan is connected.")).toBeInTheDocument();
    const request = calls.find((call) => call.url.endsWith("chatgpt-sign-in"));
    expect(request?.method).toBe("POST");
    expect(request?.body).toBeNull();
    expect(request?.headers.get("Authorization")).toBe("Bearer test-token");
    await waitFor(() => expect(within(dialog).getByText("Signed in", { exact: true })).toBeInTheDocument());
  });

  it("cancels the pending local sign-in when the dialog closes", async () => {
    const aborted = vi.fn();
    mockApi({
      ...shell,
      "/api/ai/access/list": chatGptListing(),
      "/api/ai/access/chatgpt-sign-in": (request: Request) =>
        new Promise((_, reject) => {
          request.signal.addEventListener("abort", () => {
            aborted();
            reject(new DOMException("Aborted", "AbortError"));
          });
        }),
    });
    const user = userEvent.setup();
    renderAt("/doctor?settings=ai");
    await user.click(await screen.findByRole("button", { name: "Set up ChatGPT plan" }));
    const dialog = await screen.findByRole("dialog", { name: "Set up ChatGPT plan" });
    await user.click(within(dialog).getByRole("button", { name: "Continue with ChatGPT" }));
    expect(within(dialog).getByText("Waiting for you to finish in your browser…")).toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: "Close settings" }));
    expect(aborted).toHaveBeenCalledOnce();
  });
});
