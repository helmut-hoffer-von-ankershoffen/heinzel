// `pressDoes(action)`: a plugin's page asks whether the person's press on one of its writes saves at once or asks first
// (ADR 0186), and draws its button again when that changes.
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useEffect } from "react";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { Providers, queryClient } from "@/app/providers";
import { dismissOperation, resetOperationRun, startOperation } from "@/lib/operationRun";
import { SaveOnClickSettings } from "./SaveOnClickSettings";
import { type ViewEntry, type ViewFactory, type ViewProps, ViewSlot, viewComponent, viewSDK } from "./Views";

const gesture = vi.hoisted(() => ({ pressed: false }));
vi.mock("./saveOnClick", async (original) => {
  const real = await original<typeof import("./saveOnClick")>();
  // jsdom can't make a trusted event: here each click in the view is one genuine press, used up by its first write.
  const useMockGesture = () => ({
    ...real.useGesture(),
    handlers: {
      onClickCapture: () => {
        gesture.pressed = true;
      },
      onKeyDownCapture: () => undefined,
    },
    take: () => {
      const { pressed } = gesture;
      gesture.pressed = false;
      return pressed;
    },
  });
  return { ...real, useGesture: useMockGesture };
});

const PLUGIN = "heinzel-example";
const KEY = "example:save-note";
type Choice = { on: boolean; allowed: boolean };

const operation = (name: string, more: object = {}) => ({
  kind: "operation",
  operation: name,
  inputs: ["greeting"],
  show_command: true,
  call: {
    method: "POST",
    path: `/example/${name}`,
    query: {},
    body: {},
    command: `hz example ${name}`,
    summary: `Runs ${name}.`,
    read_only: false,
    show_command: true,
    ...more,
  },
});

/** The view as the server lists it: its declared write follows the person's choice, as `consent_of` decides it. */
function listed({ on, allowed }: Choice): ViewEntry {
  const consent = !on ? null : allowed ? "click" : "offer";
  return {
    id: "example:desk",
    title: "Desk",
    fallback: "Use the CLI.",
    slot: "panel",
    order: 0,
    refresh: 60,
    abi: 1,
    section: null,
    route: null,
    bundle: "/plugin-assets/example/1/index.js",
    styles: [],
    actions: {
      greeting: operation("save-note", { consent, consent_operation: KEY, consent_plugin: PLUGIN }),
      plain: operation("rename"),
      read: operation("show", { method: "GET", body: null, read_only: true }),
      unresolved: { ...operation("gone"), call: null },
      go: { kind: "navigate", path: "/" },
      type: { kind: "command", command: "hz example rename" },
    },
    source: null,
    problem: null,
  } as unknown as ViewEntry;
}

/** hz with one plugin: it lists the view and the switch by the person's choice and takes what they change. */
function server(choice: Choice, keep?: () => Promise<Response>) {
  const reads = { views: 0 };
  const writes: string[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: Request) => {
      const { pathname } = new URL(input.url);
      if (pathname.startsWith("/api/stream/")) {
        writes.push(pathname);
        return new Response(`event: result\ndata: ${JSON.stringify({ data: "saved" })}\n\n`, {
          headers: { "Content-Type": "text/event-stream" },
        });
      }
      if (pathname === "/api/system/ui/save-on-click") {
        if (keep) return keep();
        const { state } = (await input.json()) as { state: string };
        Object.assign(choice, { on: state === "on", allowed: state === "on" });
        return Response.json([]);
      }
      if (pathname === "/api/system/ui/views") {
        reads.views += 1;
        return Response.json([listed(choice)]);
      }
      const action = { id: KEY, title: "Save a note.", command: "hz example save-note", saves: choice.allowed };
      return Response.json([{ plugin: PLUGIN, on: choice.on, actions: [action] }]);
    }),
  );
  return { reads, writes };
}

/** Every answer the view was given for its write, in the order it drew them; one entry per change. */
let heard: unknown[] = [];
let asked: ViewProps["pressDoes"] = () => undefined;
const Desk = ({ submit, pressDoes }: ViewProps) => {
  const answer = pressDoes("greeting");
  useEffect(() => {
    asked = pressDoes;
  }, [pressDoes]);
  useEffect(() => {
    heard.push(answer);
  }, [answer]);
  return (
    <button type="button" onClick={() => void submit("greeting", { greeting: "Hi" }).catch(() => undefined)}>
      {answer === "asks" ? "Save…" : "Save"}
    </button>
  );
};

function mount(component: React.ComponentType<ViewProps> = Desk) {
  const client = queryClient();
  client.setQueryData(["view-factory", "example:desk", "/plugin-assets/example/1/index.js"], () => component);
  return render(
    <Providers client={client}>
      <MemoryRouter>
        <ViewSlot slot="panel" />
        <SaveOnClickSettings plugin={PLUGIN} title="Example" />
      </MemoryRouter>
    </Providers>,
  );
}
/** The person comes back to this window; the browser's own event bubbles too. */
const comeBack = () => act(() => void document.dispatchEvent(new Event("visibilitychange", { bubbles: true })));
const button = (name: string) => screen.findByRole("button", { name });

beforeEach(() => {
  gesture.pressed = false;
  heard = [];
});
afterEach(() => {
  resetOperationRun();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("what a press does, as a view hears it", () => {
  it.each<[string, Choice, string]>([
    ["the person let it save on click", { on: true, allowed: true }, "saves"],
    ["the person was not asked yet", { on: true, allowed: false }, "asks"],
    ["the person turned saving on click off", { on: false, allowed: false }, "asks"],
  ])("is what the press then does: %s", async (_, choice, answer) => {
    const { writes } = server(choice);
    mount();
    await userEvent.click(await button(answer === "saves" ? "Save" : "Save…"));
    expect(asked("greeting")).toBe(answer);
    if (answer === "saves") await waitFor(() => expect(writes).toEqual(["/api/stream/example/save-note"]));
    else expect(await screen.findByRole("dialog")).toBeInTheDocument();
    expect(screen.queryAllByRole("dialog")).toHaveLength(answer === "saves" ? 0 : 1);
    expect(writes).toHaveLength(answer === "saves" ? 1 : 0);
    act(() => dismissOperation());
  });

  it("asks for a write that declares nothing, and says nothing about what is no write of this view", async () => {
    server({ on: true, allowed: true });
    mount();
    await button("Save");
    expect(asked("plain")).toBe("asks");
    for (const none of ["read", "unresolved", "go", "type", "missing", "other:greeting", KEY, "constructor", ""])
      expect(asked(none), none).toBeUndefined();
  });

  it("changes in an open view when the person turns the switch in Settings", async () => {
    server({ on: true, allowed: true });
    mount();
    await button("Save");
    await userEvent.click(await screen.findByRole("switch", { name: "Save on click: Example" }));
    await button("Save…");
    await userEvent.click(screen.getByRole("switch", { name: "Save on click: Example" }));
    await button("Save");
    expect(heard).toEqual(["saves", "asks", "saves"]);
  });

  it("changes on coming back from another window or the command line, however fresh the list is", async () => {
    const choice = { on: true, allowed: true };
    const { reads } = server(choice);
    mount();
    await button("Save");
    Object.assign(choice, { on: false, allowed: false });
    expect(reads.views).toBe(1);
    comeBack();
    await button("Save…");
    expect(reads.views).toBe(2);
  });

  it("changes as soon as the person keeps saving on click, and once only", async () => {
    server({ on: true, allowed: false });
    mount();
    await userEvent.click(await button("Save…"));
    await screen.findByRole("checkbox", { name: "Save on click from now on" });
    await act(() => startOperation(() => undefined));
    act(() => dismissOperation());
    await button("Save");
    await waitFor(() => expect(screen.getByTestId("save-on-click")).toHaveTextContent("Saves when you click"));
    await act(() => new Promise((done) => setTimeout(done, 20)));
    expect(heard).toEqual(["asks", "saves"]);
  });

  it("goes back to asking when that choice could not be kept", async () => {
    let answer: (response: Response) => void = () => undefined;
    server({ on: true, allowed: false }, () => new Promise((done) => (answer = done)));
    mount();
    await userEvent.click(await button("Save…"));
    await screen.findByRole("checkbox", { name: "Save on click from now on" });
    await act(() => startOperation(() => undefined));
    act(() => dismissOperation());
    await button("Save");
    await act(async () => answer(Response.json({ error: "read-only" }, { status: 400 })));
    await button("Save…");
  });

  it("is the same function while no answer changed, so a view may depend on it", async () => {
    const { reads } = server({ on: true, allowed: true });
    mount();
    await button("Save");
    const before = asked;
    comeBack();
    await waitFor(() => expect(reads.views).toBe(2));
    await act(() => new Promise((done) => setTimeout(done, 20)));
    expect(asked).toBe(before);
    expect(heard).toEqual(["saves"]);
  });
});

const root = resolve(import.meta.dirname, "../../..");

describe("the plugin SDK's own files", () => {
  it("name every feature this app has", () => {
    const types = readFileSync(resolve(root, "src/heinzel/kernel/assets/plugin-sdk/v1/index.d.ts"), "utf8");
    expect(viewSDK.features).toContain("press-answer");
    for (const feature of viewSDK.features) expect(types).toContain(`"${feature}"`);
  });

  describe("the template's view", () => {
    const starter = async () => {
      const path = "template/src/[[ package_name ]]/views/index.js.jinja";
      const source = readFileSync(resolve(root, path), "utf8").replaceAll("[[ plugin_name ]]", "example");
      const module = await import(/* @vite-ignore */ `data:text/javascript,${encodeURIComponent(source)}`);
      return module.default as ViewFactory;
    };

    it.each<[Choice, string]>([
      [{ on: true, allowed: true }, "Save greeting"],
      [{ on: true, allowed: false }, "Save greeting…"],
      [{ on: false, allowed: false }, "Save greeting…"],
    ])("words its button by the answer: %o", async (choice, words) => {
      server(choice);
      mount(viewComponent(await starter()));
      expect(await button(words)).toBeInTheDocument();
    });

    it("keeps its plain words on an older hz, which has no answer", async () => {
      const Starter = viewComponent(await starter()) as React.ComponentType<Partial<ViewProps>>;
      render(<Starter submit={async () => undefined} onClose={() => undefined} />);
      expect(await button("Save greeting")).toBeInTheDocument();
    });
  });
});
