import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { forwardRef, memo, type ReactNode, useState } from "react";
import { MemoryRouter } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Providers, queryClient } from "@/app/providers";
import { confirmOperation, dismissOperation, getRun, resetOperationRun } from "@/lib/operationRun";
import {
  formCall,
  InstalledView,
  LONG_FORM_VALUE,
  loadView,
  STYLE_WAIT_MS,
  SUMMARY_LENGTH,
  type ViewEntry,
  ViewSlot,
  viewComponent,
  viewSDK,
  viewStyles,
  withSummary,
} from "./Views";

const props = {
  data: 42,
  loading: false,
  visible: true,
  onClose: () => undefined,
  flowing: false,
  compact: false,
  run: () => undefined,
  submit: async () => undefined,
  pressDoes: () => undefined,
};

const Plain = () => <p>Independent view</p>;

describe("installed view SDK", () => {
  it.each(["plain", "memo", "forwardRef"])("accepts a valid %s React component", (kind) => {
    const source =
      kind === "memo"
        ? memo(Plain)
        : kind === "forwardRef"
          ? forwardRef<HTMLParagraphElement>(() => <p>Independent view</p>)
          : Plain;
    const Component = viewComponent(() => source);
    render(<Component {...props} />);
    expect(screen.getByText("Independent view")).toBeInTheDocument();
  });
  it("rejects factories that cannot supply a React element type", () => {
    expect(() => viewComponent(null)).toThrow("factory is missing");
    expect(() => viewComponent(() => ({}))).toThrow("returned no component");
  });
  it("refuses incompatible ABI and remote code before any module can execute", async () => {
    const entry = {
      abi: 999,
      bundle: "/plugin-assets/arbitrary/digest/index.js",
      fallback: "Use the CLI.",
      problem: null,
    } as ViewEntry;
    await expect(loadView(entry)).rejects.toThrow("Use the CLI");
    await expect(loadView({ ...entry, abi: 1, bundle: "https://outside.example/view.js" })).rejects.toThrow(
      "installed local asset",
    );
  });
});

describe("an installed view", () => {
  it("says it is loading, and its fallback only once it cannot be shown", async () => {
    const entry: ViewEntry = {
      id: "example:panel",
      title: "Example",
      fallback: "Example is unavailable; use the CLI.",
      slot: "panel",
      order: 0,
      refresh: 60,
      abi: 1,
      section: null,
      route: null,
      bundle: "/plugin-assets/example/missing/index.js",
      styles: [],
      actions: {},
      source: null,
      problem: null,
    };
    render(
      <Providers client={queryClient()}>
        <MemoryRouter>
          <InstalledView entry={entry} onClose={() => undefined} />
        </MemoryRouter>
      </Providers>,
    );
    expect(screen.getByRole("status")).toHaveTextContent(`Opening ${entry.title}…`);
    expect(screen.queryByText(entry.fallback)).not.toBeInTheDocument();
    expect(await screen.findByText(entry.fallback)).toBeInTheDocument();
  });
});

describe("a background view", () => {
  const entry: ViewEntry = {
    id: "example:store",
    title: "Example: details and pictures",
    fallback: "Example's details could not be loaded.",
    slot: "background",
    order: 0,
    refresh: 300,
    abi: 1,
    section: null,
    route: null,
    bundle: "/plugin-assets/example/store/index.js",
    styles: [],
    actions: {},
    source: null,
    problem: null,
  };
  const show = (shown: ViewEntry, component?: () => ReactNode) => {
    const client = queryClient();
    if (component) client.setQueryData(["view-factory", shown.id, shown.bundle], () => component);
    return render(
      <Providers client={client}>
        <MemoryRouter>
          <main data-testid="room">
            <InstalledView entry={shown} onClose={() => undefined} />
          </main>
        </MemoryRouter>
      </Providers>,
    );
  };
  // It once stood beside the page with a loading bar: half the window, and on a phone all of it.
  it("takes no room while it loads and when its file is missing", async () => {
    show(entry);
    expect(screen.getByTestId("room")).toBeEmptyDOMElement();
    await act(() => new Promise((resolve) => setTimeout(resolve, 100)));
    expect(screen.getByTestId("room")).toBeEmptyDOMElement();
  });
  it("takes no room when it cannot be shown", () => {
    show({ ...entry, problem: "Example needs a newer Heinzel." });
    expect(screen.getByTestId("room")).toBeEmptyDOMElement();
  });
  it("takes no room when it breaks while it is drawn", () => {
    vi.spyOn(console, "error").mockImplementation(() => undefined);
    show(entry, () => {
      throw new Error("broken");
    });
    expect(screen.queryByText(entry.fallback)).toBeNull();
  });
});

const Tasks = ({ data, loading }: { data: unknown; loading: boolean }) => {
  const [open, setOpen] = useState(false);
  return (
    <section>
      <p>{loading ? "Loading tasks" : `Tasks: ${String((data as { count: number } | undefined)?.count)}`}</p>
      <button type="button" onClick={() => setOpen(true)}>
        Details
      </button>
      {open && <p role="dialog">Details sheet</p>}
    </section>
  );
};

describe("a view whose data stops answering", () => {
  const entry: ViewEntry = {
    id: "example:tasks",
    title: "Tasks",
    fallback: "Tasks are unavailable; use the CLI.",
    slot: "page",
    order: 0,
    refresh: 60,
    abi: 1,
    section: null,
    route: "/plugins/example/tasks",
    bundle: "/plugin-assets/example/tasks/index.js",
    styles: [],
    actions: {},
    source: { path: "/example/tasks", method: "GET", query: {} },
    problem: null,
  };
  let answer: () => Response;
  const show = () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (request: Request) =>
        new URL(request.url).pathname === "/api/example/tasks" ? answer() : new Response("{}", { status: 404 }),
      ),
    );
    const client = queryClient();
    client.setQueryData(["view-factory", entry.id, entry.bundle], () => Tasks);
    render(
      <Providers client={client}>
        <MemoryRouter>
          <InstalledView entry={entry} onClose={() => undefined} />
        </MemoryRouter>
      </Providers>,
    );
    const refresh = () => act(() => client.refetchQueries({ queryKey: ["view-data", entry.id] }));
    return refresh;
  };
  afterEach(() => vi.unstubAllGlobals());

  it("keeps the page, its open sheet and its last data, and says since when it is not fresh", async () => {
    answer = () => Response.json({ count: 3 });
    const refresh = show();
    expect(await screen.findByText("Tasks: 3")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Details" }));
    answer = () => new Response("busy", { status: 503 });
    await refresh();
    expect(await screen.findByText(/^Not up to date · as of \d\d:\d\d$/)).toBeInTheDocument();
    expect(screen.getByText("Tasks: 3")).toBeInTheDocument();
    expect(screen.getByRole("dialog")).toHaveTextContent("Details sheet");
    expect(screen.queryByText(entry.fallback)).not.toBeInTheDocument();
    answer = () => Response.json({ count: 4 });
    await refresh();
    expect(await screen.findByText("Tasks: 4")).toBeInTheDocument();
    expect(screen.queryByText(/^Not up to date/)).not.toBeInTheDocument();
    expect(screen.getByRole("dialog")).toBeInTheDocument();
  });

  it("says with its read which device asks, so that the weather is for where its person is", async () => {
    answer = () => Response.json({ count: 3 });
    show();
    expect(await screen.findByText("Tasks: 3")).toBeInTheDocument();
    const asked = vi.mocked(fetch).mock.calls.map(([request]) => request as Request);
    const read = asked.find((request) => new URL(request.url).pathname === "/api/example/tasks");
    expect(read?.headers.get("X-Heinzel-Device")).toBeTruthy();
    expect(read?.headers.get("X-Heinzel-Clock")).toBe(Intl.DateTimeFormat().resolvedOptions().timeZone);
  });

  it("shows no old data once the server refuses this browser", async () => {
    answer = () => Response.json({ count: 3 });
    const refresh = show();
    expect(await screen.findByText("Tasks: 3")).toBeInTheDocument();
    answer = () => new Response("refused", { status: 403 });
    await refresh();
    expect(await screen.findByText(entry.fallback)).toBeInTheDocument();
    expect(screen.queryByText("Tasks: 3")).not.toBeInTheDocument();
  });

  it("shows the fallback only when there never was any data", async () => {
    answer = () => new Response("busy", { status: 503 });
    show();
    expect(await screen.findByText(entry.fallback)).toBeInTheDocument();
    expect(screen.queryByText(/^Not up to date/)).not.toBeInTheDocument();
  });
});

let styledRenders = 0;
const STYLED_SHEET = "/plugin-assets/example/styled/style.css";
const Styled = ({ data }: { data: unknown }) => {
  styledRenders += 1;
  return <p>Styled view {String(data ?? "waiting")}</p>;
};

describe("a view's stylesheet", () => {
  const sheet = (href: string) =>
    document.head.querySelector<HTMLLinkElement>(
      `link[rel="stylesheet"][href="${new URL(href, location.origin).href}"]`,
    );

  it("never holds back the panel's paint while it is still loading (kmc9s)", async () => {
    const entry: ViewEntry = {
      id: "example:styled",
      title: "Styled",
      fallback: "Styled is unavailable; use the CLI.",
      slot: "panel",
      order: 0,
      refresh: 60,
      abi: 1,
      section: null,
      route: null,
      bundle: "/plugin-assets/example/styled/index.js",
      styles: [STYLED_SHEET],
      actions: {},
      source: null,
      problem: null,
    };
    const client = queryClient();
    client.setQueryData(["view-factory", entry.id, entry.bundle], () => Styled);
    render(
      <Providers client={client}>
        <MemoryRouter>
          <InstalledView entry={entry} onClose={() => undefined} />
        </MemoryRouter>
      </Providers>,
    );
    // jsdom never loads the sheet, so it stays pending for the whole test, like a sheet a busy page cannot finish.
    expect(await screen.findByText("Styled view waiting", undefined, { timeout: 1000 })).toBeInTheDocument();
    expect(sheet(STYLED_SHEET)).not.toBeNull();
    expect(document.querySelectorAll(`link[href$="styled/style.css"]`)).toHaveLength(1);
    expect(styledRenders).toBeLessThan(10);
  });

  it("goes with the version of the plugin it came with, and comes back with it", async () => {
    const version = (name: string): ViewEntry => ({
      id: "example:raised",
      title: "Raised",
      fallback: "Raised is unavailable; use the CLI.",
      slot: "panel",
      order: 0,
      refresh: 60,
      abi: 1,
      section: null,
      route: null,
      bundle: `/plugin-assets/example/${name}/index.js`,
      styles: [`/plugin-assets/example/${name}/style.css`],
      actions: {},
      source: null,
      problem: null,
    });
    let listed = [version("old")];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (request: Request) =>
        new URL(request.url).pathname === "/api/system/ui/views"
          ? Response.json(listed)
          : new Response("{}", { status: 404 }),
      ),
    );
    try {
      const client = queryClient();
      for (const name of ["old", "new"])
        client.setQueryData(["view-factory", "example:raised", version(name).bundle], () => () => <p>{name} view</p>);
      render(
        <Providers client={client}>
          <MemoryRouter>
            <ViewSlot slot="panel" />
          </MemoryRouter>
        </Providers>,
      );
      const other = "/plugin-assets/example/new/style.css";
      const own = "/plugin-assets/example/old/style.css";
      const update = (entries: ViewEntry[]) => {
        listed = entries;
        return act(() => client.refetchQueries({ queryKey: ["ui", "views"] }));
      };
      expect(await screen.findByText("old view")).toBeInTheDocument();
      expect(sheet(own)).not.toBeNull();
      await update([version("new")]);
      expect(await screen.findByText("new view")).toBeInTheDocument();
      expect(sheet(other)).not.toBeNull();
      expect(sheet(own)).toBeNull(); // a rule the new version no longer has would go on until a reload
      await update([version("old")]);
      expect(await screen.findByText("old view")).toBeInTheDocument();
      expect(sheet(own)).not.toBeNull();
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it("waits for a sheet only until it loaded, failed or the budget ran out", async () => {
    vi.useFakeTimers();
    try {
      let done = false;
      void viewStyles(["/plugin-assets/example/slow/style.css"]).then(() => {
        done = true;
      });
      await vi.advanceTimersByTimeAsync(STYLE_WAIT_MS - 1);
      expect(done).toBe(false);
      await vi.advanceTimersByTimeAsync(1);
      expect(done).toBe(true);

      let failed = false;
      void viewStyles(["/plugin-assets/example/broken/style.css"]).then(() => {
        failed = true;
      });
      sheet("/plugin-assets/example/broken/style.css")?.dispatchEvent(new Event("error"));
      await vi.advanceTimersByTimeAsync(0);
      expect(failed).toBe(true);
    } finally {
      vi.useRealTimers();
    }
  });
});

const report = {
  kind: "operation" as const,
  operation: "submit",
  arguments: {},
  inputs: ["text"],
  show_command: true,
  call: {
    method: "POST" as const,
    path: "/issues/submit",
    query: {},
    body: {},
    command: "hz issues submit",
    summary: "Report a problem or request something.",
    read_only: false,
    show_command: true,
  },
};

describe("a view's form", () => {
  afterEach(() => resetOperationRun());
  it("sends only declared inputs of a private mutation, shown as they will run", () => {
    const call = formCall(report, { text: "It's broken" });
    expect(call.body).toEqual({ text: "It's broken" });
    expect(call.command).toBe(`hz issues submit --text 'It'"'"'s broken'`);
    expect(() => formCall(report, { other: "x" })).toThrow("This form takes no other");
    expect(() => formCall(report, { text: Number.NaN })).toThrow("text must be");
    expect(() => formCall({ ...report, call: { ...report.call, body: null } }, { text: "x" })).toThrow();
    expect(() => formCall({ kind: "navigate", path: "/" }, { text: "x" })).toThrow();
    expect(() => formCall(undefined, {})).toThrow();
  });
  it("shows a long value shortened and still sends all of it", () => {
    const data = "A".repeat(LONG_FORM_VALUE + 1);
    const form = { ...report, inputs: ["text", "file_data", "short"] };
    const call = formCall(form, { text: "x", file_data: data, short: "B".repeat(LONG_FORM_VALUE) });
    expect(call.body).toEqual({ text: "x", file_data: data, short: "B".repeat(LONG_FORM_VALUE) });
    expect(call.command).toContain(`--file-data '${"A".repeat(200)}…' (2,001 characters)`);
    expect(call.command).toContain(`--short '${"B".repeat(LONG_FORM_VALUE)}'`);
    expect(call.command.length).toBeLessThan(LONG_FORM_VALUE + 400);
    expect(viewSDK.features).toContain("form-long-values");
    expect(viewSDK.features).toContain("settings-diagnostics");
    expect(viewSDK.features).toContain("open-link");
    expect(viewSDK.openLink).toBeTypeOf("function");
  });
  it("fills the declared words with what was typed and takes the page's summary as one plain line", () => {
    const worded = {
      ...report,
      show_command: false,
      call: { ...report.call, show_command: false, confirm: "Report {text}", confirm_detail: "Sends {text} now" },
    };
    const call = formCall(worded, { text: "a\nbroken\u0007 printer" });
    expect(call.confirm).toBe("Report a broken printer");
    expect(call.confirm_detail).toBe("Sends a broken printer now");
    expect(call.body).toEqual({ text: "a\nbroken\u0007 printer" });
    const counted = formCall(worded, { text: "x" }, { summary: "Save 10 verdicts:\n7 approved, <b>2</b> rejected" });
    expect(counted.confirm_detail).toBe("Save 10 verdicts: 7 approved, <b>2</b> rejected");
    const long = withSummary(report.call, { summary: "y".repeat(SUMMARY_LENGTH + 50) });
    expect(long.confirm_detail).toHaveLength(SUMMARY_LENGTH);
    expect(long.confirm_detail?.endsWith("…")).toBe(true);
    expect(withSummary(report.call, { summary: "  " })).toBe(report.call);
    expect(viewSDK.features).toContain("confirm-summary");
    expect(viewSDK.features).toContain("save-on-click");
  });
  it("asks first and fails when the person cancels", async () => {
    const pending = confirmOperation(formCall(report, { text: "x" }));
    expect(getRun().stage).toBe("confirm");
    dismissOperation();
    await expect(pending).rejects.toThrow("Cancelled");
  });
});
