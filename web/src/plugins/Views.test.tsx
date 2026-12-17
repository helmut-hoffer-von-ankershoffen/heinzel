import { render, screen } from "@testing-library/react";
import { forwardRef, memo } from "react";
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
      bundle: "/plugin-assets/arbitrary/view/digest/index.js",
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
      bundle: "/plugin-assets/example/view/missing/index.js",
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
    expect(screen.getByRole("status")).toHaveTextContent("Loading");
    expect(screen.queryByText(entry.fallback)).not.toBeInTheDocument();
    expect(await screen.findByText(entry.fallback)).toBeInTheDocument();
  });
});

let styledRenders = 0;
const STYLED_SHEET = "/plugin-assets/example/view/styled/style.css";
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
      bundle: "/plugin-assets/example/view/styled/index.js",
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

  it("waits for a sheet only until it loaded, failed or the budget ran out", async () => {
    vi.useFakeTimers();
    try {
      let done = false;
      void viewStyles(["/plugin-assets/example/view/slow/style.css"]).then(() => {
        done = true;
      });
      await vi.advanceTimersByTimeAsync(STYLE_WAIT_MS - 1);
      expect(done).toBe(false);
      await vi.advanceTimersByTimeAsync(1);
      expect(done).toBe(true);

      let failed = false;
      void viewStyles(["/plugin-assets/example/view/broken/style.css"]).then(() => {
        failed = true;
      });
      sheet("/plugin-assets/example/view/broken/style.css")?.dispatchEvent(new Event("error"));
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
