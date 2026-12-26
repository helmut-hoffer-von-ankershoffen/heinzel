import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { doctor, shell } from "@/test/fixtures";
import { expectAccessible, mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";

const bucket = (kind: string, name: string, plugin: string | null, cpu: number, share: number) => ({
  kind,
  name,
  plugin,
  cpu_percent: cpu,
  share,
});

const process = (over: Record<string, unknown> = {}, window: Record<string, unknown> = {}, pid = 4821) => ({
  facts: {
    role: "web",
    name: "hz",
    pid,
    parent_name: "launchd",
    started_at: "2026-12-06T07:12:04Z",
    uptime_seconds: 10260,
    threads: 14,
    children: 2,
    top_children: ["git", "node"],
    rss_mb: 312.4,
    peak_rss_mb: 401.9,
    open_files: 87,
  },
  windows: [
    {
      seconds: 300,
      covered_seconds: 300,
      cpu_percent: 45.5,
      buckets: [
        bucket("connector", "github", "heinzel-github", 22, 0.6),
        bucket("operation", "org.attention", null, 9.5, 0.3),
        bucket("native", "native/unattributed", null, 2, 0.1),
      ],
      heads: [
        { head: "rest", cpu_percent: 30, share: 0.7 },
        { head: "mcp", cpu_percent: 15, share: 0.3 },
      ],
      ...window,
    },
  ],
  sampler: { state: "running", interval_ms: 100, overhead_percent: 0.4, precision: "exact" },
  sampled_at: "2026-12-06T10:00:00Z",
  ...over,
});

const overview = (
  processes: unknown[],
  verdict = "hz web uses 46% of one core over 5 minutes, mostly connector github.",
) => ({
  verdict,
  window: 300,
  report: { processes, problems: [] },
});

const open = (answer: unknown) => {
  const { calls } = mockApi({ ...shell, "/api/system/doctor": doctor, "/api/system/doctor/activity": answer });
  return { ...renderAt("/doctor"), calls };
};

describe("Doctor process activity", () => {
  it("leads with the verdict, then the share bar, who asked and the process facts", async () => {
    const { container } = open(overview([process()]));
    const section = (await screen.findByRole("heading", { name: "Process activity" })).closest(
      "section",
    ) as HTMLElement;
    expect(await within(section).findByText(/uses 46% of one core/)).toBeInTheDocument();
    expect(within(section).getByRole("img", { name: /github 60%, org\.attention 30%/ })).toBeInTheDocument();
    expect(within(section).getByRole("img", { name: /Web and REST 70%/ })).toBeInTheDocument();
    expect(within(section).getByText("2 h 51 min")).toBeInTheDocument();
    expect(within(section).getByText("2 (git, node)")).toBeInTheDocument();
    await expectAccessible(container);
  });

  it("says beside each chart where its figures come from, and what is estimated", async () => {
    const about = {
      work: { how: "Each look charges the time." },
      work_estimated: { how: "The total is split evenly." },
      heads: { how: "Charged by how it was asked for." },
      process: { where: "The computer's own list of programs." },
      compute: { missing: "Programs that have already ended." },
    };
    const said = async () => {
      const signs = await screen.findAllByRole("button", { name: "About these numbers" });
      const texts: string[] = [];
      for (const sign of signs) {
        await userEvent.click(sign);
        texts.push(screen.getByRole("dialog", { name: "About these numbers" }).textContent ?? "");
        await userEvent.keyboard("{Escape}");
      }
      return texts;
    };
    const { unmount } = open({ ...overview([process()]), about });
    const [work, heads, facts] = await said();
    expect(work).toContain(about.work.how);
    expect(work).toContain("Last read");
    expect(heads).toContain(about.heads.how);
    expect(facts).toContain(about.process.where);
    unmount();
    const sampler = { state: "running", interval_ms: 100, overhead_percent: 0.4, precision: "estimated" };
    open({ ...overview([process({ sampler })]), about });
    expect((await said())[0]).toContain(about.work_estimated.how);
  });

  it("switches the window by asking again, with the window in the request", async () => {
    const { calls } = open(overview([process()]));
    const group = await screen.findByRole("group", { name: "Time span" });
    expect(within(group).getByRole("radio", { name: "5 min" })).toBeChecked();
    await userEvent.click(within(group).getByRole("radio", { name: "1 hour" }));
    expect(within(group).getByRole("radio", { name: "1 hour" })).toBeChecked();
    await screen.findByRole("radio", { name: "1 hour", checked: true });
    expect(calls.some((call) => call.url.includes("window=3600"))).toBe(true);
  });

  it("says warming up, estimated, off and paused in words", async () => {
    open(
      overview([
        process(
          { sampler: { state: "running", interval_ms: 100, overhead_percent: 0.4, precision: "estimated" } },
          { covered_seconds: 30 },
        ),
        process({ sampler: { state: "off", interval_ms: 0, overhead_percent: 0, precision: "exact" } }, {}, 4822),
        process({ sampler: { state: "paused", interval_ms: 0, overhead_percent: 0, precision: "exact" } }, {}, 4823),
      ]),
    );
    expect(await screen.findByText(/Warming up: 30 of 300 seconds seen/)).toBeInTheDocument();
    expect(screen.getByText(/Estimated: this system has no per-thread/)).toBeInTheDocument();
    expect(screen.getAllByText(/Sampling is off/).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/Sampling is paused/).length).toBeGreaterThan(0);
  });

  it("lists further processes as collapsed rows", async () => {
    open(overview([process(), process({}, { cpu_percent: 3 }, 9)]));
    expect(await screen.findAllByText("pid 9")).not.toHaveLength(0);
    expect(document.querySelectorAll("[data-process-activity] details")).toHaveLength(1);
  });

  it("says when no process has reported", async () => {
    open(overview([], "Process activity is not available: no long-lived hz process has reported yet."));
    expect(await screen.findByText(/No hz process has reported yet/)).toBeInTheDocument();
  });

  it("shows an error when the report cannot be read", async () => {
    open({ status: 500, body: { detail: "boom" } });
    expect(await screen.findByRole("alert")).toBeInTheDocument();
  });
});

describe("Doctor process activity page", () => {
  const compute = {
    window: 300,
    estimated: false,
    families: [
      { name: "Python", processes: 3, cpu_seconds: 51.2, cpu_percent: 17.1, share: 0.8 },
      { name: "Web content", processes: 2, cpu_seconds: 12.8, cpu_percent: 4.3, share: 0.2 },
      {
        name: "Other",
        processes: 1,
        cpu_seconds: 2,
        cpu_percent: 0.7,
        share: 0.03,
        members: [
          {
            name: "Heinzel Notifier",
            process: "Heinzel Notifier",
            pid: 810,
            parent: "Heinzel app",
            cpu_seconds: 2,
            cpu_percent: 0.7,
            share: 0.03,
          },
        ],
      },
      {
        name: "Tools",
        processes: 1,
        cpu_seconds: 4,
        cpu_percent: 1.3,
        share: 0.06,
        members: [
          {
            name: "Google Workspace CLI (gws)",
            process: "gws",
            pid: 702,
            parent: "hz daemon",
            cpu_seconds: 4,
            cpu_percent: 1.3,
            share: 0.06,
          },
        ],
      },
    ],
  };
  const long = bucket("internal", "hz modules.system.doctor.activity.sampler.reader", null, 1, 0.05);
  const job = bucket("job", "org:calendar-reminders", null, 3, 0.1);

  it("lists every kind of work by its whole name, its kind in words, and compute by kind", async () => {
    const scrolled = vi.fn();
    Element.prototype.scrollIntoView = scrolled;
    mockApi({
      ...shell,
      "/api/system/doctor/activity": {
        ...overview([process({}, { buckets: [...(process().windows[0]?.buckets ?? []), long, job] })]),
        compute,
      },
    });
    const { container } = renderAt("/doctor/activity?show=compute");
    const table = (await screen.findAllByRole("table"))[0] as HTMLElement;
    expect(within(table).getByText("hz modules.system.doctor.activity.sampler.reader")).toBeInTheDocument();
    expect(within(table).getByText("Calendar reminders")).toBeInTheDocument();
    expect(within(table).getByText("org:calendar-reminders")).toBeInTheDocument();
    expect(within(table).getByText("scheduled job")).toBeInTheDocument();
    expect(within(table).getAllByRole("row")).toHaveLength(6);
    // The kind is said in words, the plugin in its own column, never one for the other.
    const github = within(table).getByText("github").closest("tr") as HTMLElement;
    expect(within(github).getByText("connector")).toBeInTheDocument();
    expect(within(github).getByText("heinzel-github")).toBeInTheDocument();
    const kinds = screen.getByRole("heading", { name: "Compute by kind" }).closest("section") as HTMLElement;
    expect(kinds).toHaveAttribute("id", "compute");
    expect(within(kinds).getByText("Web content")).toBeInTheDocument();
    expect(within(kinds).getByText("51.2 s")).toBeInTheDocument();
    // Each family names its members and who started them; Other is no black box.
    const gws = within(kinds).getByText("Google Workspace CLI (gws)").closest("tr") as HTMLElement;
    expect(within(gws).getByText("gws")).toBeInTheDocument();
    expect(within(gws).getByText("from hz daemon")).toBeInTheDocument();
    expect(within(gws).getByText("pid 702")).toBeInTheDocument();
    const notifier = within(kinds).getByText("Heinzel Notifier").closest("tr") as HTMLElement;
    expect(within(notifier).getByText("from Heinzel app")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "All checks" })).toBeInTheDocument();
    // Opened from the card's compute view, the page starts at compute by kind.
    expect(scrolled.mock.contexts[0]).toBe(kinds);
    await expectAccessible(container);
  });
});
