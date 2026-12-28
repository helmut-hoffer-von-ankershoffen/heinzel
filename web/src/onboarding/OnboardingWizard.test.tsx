import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";
import { connectTerminal, runInTerminal } from "@/lib/terminal";
import { config, doctor, noTeam, profile, shell } from "@/test/fixtures";
import { eventStream, expectAccessible, mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";
import { Onboarding } from "./OnboardingWizard";
import { loadProgress, setupIncomplete } from "./progress";

const answers = {
  ...shell,
  "/api/system/doctor": doctor,
  "/api/team/show": noTeam,
  "/api/system/daemon/jobs": [],
  "/api/system/layer/list": {
    layers: [
      {
        name: "acme-payments",
        label: "team",
        module: "acme_payments",
        parent: "acme",
        hint: null,
        adapters: ["jira:tracker"],
        playbook: "Weekly status for payments",
      },
    ],
    next: [],
    problems: [],
  },
  "/api/system/config/set": { section: "org", key: "role", value: "engineer", scope: "user", path: "/tmp/x" },
};

const newcomer = {
  ...profile,
  handle: null,
  role: null,
  timezone: null,
  complete: false,
  missing: ["org.handle", "org.role", "org.timezone"],
};

function mockProfile(rejectedHandle?: string) {
  let saved: typeof profile = { ...newcomer };
  return mockApi({
    ...answers,
    "/api/org/show": () => saved,
    "/api/system/config/set": (request: Request) => {
      const { searchParams } = new URL(request.url);
      const key = searchParams.get("key") ?? "";
      const raw = searchParams.get("value");
      const value = raw?.startsWith('"') ? JSON.parse(raw) : raw;
      if (key === "org.handle" && value === rejectedHandle)
        return { status: 400, body: { error: "The handle could not be saved." } };
      const missing = saved.missing.filter((field) => field !== key);
      saved = { ...saved, [key.slice(4)]: value, missing, complete: missing.length === 0 };
      return { ...answers["/api/system/config/set"], key, value };
    },
  });
}

afterEach(() => {
  localStorage.clear();
  vi.restoreAllMocks();
});

describe("progress", () => {
  it("uses backend readiness, including when only a handle is missing", () => {
    expect(setupIncomplete(undefined)).toBe(false);
    expect(setupIncomplete(profile)).toBe(false);
    expect(setupIncomplete(newcomer)).toBe(true);
    expect(setupIncomplete({ ...profile, handle: null, complete: false, missing: ["org.handle"] })).toBe(true);
    localStorage.setItem("hz.onboarding", "{not json");
    expect(loadProgress()).toEqual({ step: "you", visited: [], closed: false });
    localStorage.setItem("hz.onboarding", JSON.stringify({ step: "nope", visited: ["look", "x"], closed: true }));
    expect(loadProgress()).toEqual({ step: "you", visited: ["look"], closed: true });
  });
});

describe("Onboarding", { timeout: 20_000 }, () => {
  it.each(["failed", "hung"])("temporarily escapes an initial %s read without saving completion", async (state) => {
    const saved = JSON.stringify({ step: "you", visited: [], closed: false });
    localStorage.setItem("hz.onboarding", saved);
    let finish!: (value: typeof profile) => void;
    const pending = new Promise<typeof profile>((resolve) => {
      finish = resolve;
    });
    mockApi({
      ...answers,
      "/api/org/show": () => (state === "hung" ? pending : { status: 400, body: { error: "unavailable" } }),
    });
    const user = userEvent.setup();
    renderAt("/doctor?onboarding=");
    const dialog = await screen.findByRole("dialog", { name: "Set up hz" });
    if (state === "failed") await within(dialog).findByRole("alert");
    expect(within(dialog).getByRole("button", { name: "Try again" })).toBeEnabled();
    expect(within(dialog).getByRole("button", { name: "Next" })).toBeDisabled();
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog", { name: "Set up hz" })).not.toBeInTheDocument();
    expect(localStorage.getItem("hz.onboarding")).toBe(saved);
    if (state === "hung") {
      finish(newcomer);
      const required = await screen.findByRole("dialog", { name: "Set up hz" });
      expect(await within(required).findByLabelText("Handle")).toBeInTheDocument();
      expect(within(required).getByRole("button", { name: "Close setup" })).toBeDisabled();
    }
  });

  it("holds the first read without losing a healthy user's saved dismissal", async () => {
    const saved = JSON.stringify({ step: "first", visited: ["you"], closed: true });
    localStorage.setItem("hz.onboarding", saved);
    let finish!: (value: typeof profile) => void;
    const pending = new Promise<typeof profile>((resolve) => {
      finish = resolve;
    });
    mockApi({ ...answers, "/api/org/show": () => pending });
    renderAt("/doctor");
    const dialog = await screen.findByRole("dialog", { name: "Set up hz" });
    expect(within(dialog).getByRole("button", { name: "Close setup" })).toBeEnabled();
    expect(localStorage.getItem("hz.onboarding")).toBe(saved);
    finish(profile);
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Set up hz" })).not.toBeInTheDocument());
    expect(localStorage.getItem("hz.onboarding")).toBe(saved);
  });

  it("does not flash setup over the page while a healthy profile's first read is answered", async () => {
    let finish!: (value: typeof profile) => void;
    const pending = new Promise<typeof profile>((resolve) => {
      finish = resolve;
    });
    mockApi({ ...answers, "/api/org/show": () => pending });
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
    try {
      renderAt("/doctor");
      await act(async () => {
        await vi.advanceTimersByTimeAsync(50);
      });
      expect(screen.queryByRole("dialog", { name: "Set up hz" })).not.toBeInTheDocument();
      await act(async () => {
        finish(profile);
        await vi.advanceTimersByTimeAsync(600);
      });
      expect(screen.queryByRole("dialog", { name: "Set up hz" })).not.toBeInTheDocument();
    } finally {
      vi.useRealTimers();
    }
  });

  it("does not come over the page of someone hz knew last time while the profile is slow", async () => {
    mockApi(answers);
    const before = renderAt("/doctor");
    await waitFor(() => expect(localStorage.getItem("hz.onboarding.known")).toBe("true"));
    before.unmount();
    let finish!: (value: typeof profile) => void;
    const pending = new Promise<typeof profile>((resolve) => {
      finish = resolve;
    });
    mockApi({ ...answers, "/api/org/show": () => pending });
    renderAt("/doctor");
    // The slow answer: longer than a browser that knows nobody waits before the wizard opens.
    await act(() => new Promise((resolve) => setTimeout(resolve, 700)));
    expect(screen.queryByRole("dialog", { name: "Set up hz" })).not.toBeInTheDocument();
    // The answer decides: whoever is not known any more gets the wizard, and the next start waits for it again.
    finish(newcomer);
    expect(await screen.findByRole("dialog", { name: "Set up hz" })).toBeInTheDocument();
    expect(localStorage.getItem("hz.onboarding.known")).toBeNull();
  });

  it("does not reopen setup when a healthy profile refresh fails", async () => {
    let fail = false;
    mockApi({ ...answers, "/api/org/show": () => (fail ? { status: 400, body: { error: "unavailable" } } : profile) });
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={client}>
        <MemoryRouter>
          <Onboarding />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    await waitFor(() => expect(client.getQueryData(["org", "show"])).toBeDefined());
    expect(screen.queryByRole("dialog", { name: "Set up hz" })).not.toBeInTheDocument();
    fail = true;
    await act(async () => {
      await client.invalidateQueries({ queryKey: ["org", "show"] });
    });
    expect(screen.queryByRole("dialog", { name: "Set up hz" })).not.toBeInTheDocument();
  });

  it("leaves an unreachable hz to the splash: no wizard and no second alert behind it", async () => {
    const { calls } = mockApi({ ...answers, "/api/org/show": { status: 503, body: { error: "hz isn't answering" } } });
    renderAt("/doctor");
    // The read and its one retry both fail: the wizard that waited for them closes instead of reporting it.
    await waitFor(() => expect(calls.filter((call) => call.url.includes("/api/org/show")).length).toBe(2), {
      timeout: 5000,
    });
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Set up hz" })).not.toBeInTheDocument());
    expect(screen.queryByText(/couldn't check your profile/)).not.toBeInTheDocument();
  });

  it.each([false, true])(
    "gates an unknown profile and lets a first-load failure recover (legacy closed: %s)",
    async (closed) => {
      if (closed)
        localStorage.setItem("hz.onboarding", JSON.stringify({ step: "first", visited: ["you"], closed: true }));
      let fail = true;
      mockApi({
        ...answers,
        "/api/org/show": () => (fail ? { status: 400, body: { error: "profile unavailable" } } : newcomer),
      });
      const user = userEvent.setup();
      renderAt("/doctor");
      const dialog = await screen.findByRole("dialog", { name: "Set up hz" });
      expect(await within(dialog).findByText(/couldn't check your profile/)).toHaveAttribute("role", "alert");
      expect(within(dialog).getByRole("button", { name: "Close setup" })).toBeEnabled();
      await user.click(within(dialog).getByRole("button", { name: "Open profile settings" }));
      const settings = await screen.findByRole("dialog", { name: "Settings" });
      await user.click(within(settings).getByRole("button", { name: "Close settings" }));
      fail = false;
      const resumed = await screen.findByRole("dialog", { name: "Set up hz" });
      await user.click(within(resumed).getByRole("button", { name: "Try again" }));
      expect(await within(resumed).findByLabelText("Handle")).toBeInTheDocument();
      expect(within(resumed).getByRole("button", { name: "Next" })).toBeDisabled();
    },
  );

  it("stays closed once hz knows you, and opens from the account menu", async () => {
    mockApi(answers);
    const user = userEvent.setup();
    renderAt("/doctor");
    await user.click(await screen.findByRole("button", { name: /mira/i }, { timeout: 5000 }));
    expect(screen.queryByRole("dialog", { name: "Set up hz" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("menuitem", { name: "Set up hz" }));
    expect(await screen.findByRole("dialog", { name: "Set up hz" })).toBeInTheDocument();
  });

  it("reopens a legacy dismissal and requires a persisted handle, role and zone before leaving the first step", async () => {
    localStorage.setItem("hz.onboarding", JSON.stringify({ step: "first", visited: ["you"], closed: true }));
    const { calls } = mockProfile();
    const user = userEvent.setup();
    const { container } = renderAt("/doctor");
    const dialog = await screen.findByRole("dialog", { name: "Set up hz" });
    await within(dialog).findByLabelText("Handle");
    expect(within(dialog).getByRole("heading", { name: "Who you are" })).toHaveFocus();
    const next = within(dialog).getByRole("button", { name: "Next" });
    expect(next).toBeDisabled();
    // Each field's save line is there before the first save, so a save never moves the control being pressed.
    expect(
      within(dialog)
        .getAllByRole("status")
        .filter((line) => line.textContent === ""),
    ).toHaveLength(4);
    expect(within(dialog).getByRole("button", { name: "Close setup" })).toBeDisabled();
    expect(within(dialog).queryByRole("button", { name: "Skip" })).not.toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: /Meet your first/ })).toBeDisabled();
    await user.keyboard("{Escape}");
    expect(dialog).toBeInTheDocument();
    await expectAccessible(container);

    await user.type(await within(dialog).findByLabelText("Handle"), "mira{Enter}");
    await user.selectOptions(within(dialog).getByLabelText("Role"), "engineer");
    await waitFor(() =>
      expect(calls.some((call) => call.url.includes("/api/system/config/set") && call.url.includes("org.role"))).toBe(
        true,
      ),
    );
    expect(next).toBeDisabled();
    await user.click(within(dialog).getByRole("button", { name: /Use this browser's/ }));
    await waitFor(() => expect(next).toBeEnabled());
    await user.click(next);
    expect(within(dialog).getByRole("heading", { name: "Your team" })).toHaveFocus();
    expect(within(dialog).getByRole("button", { name: "Join this team" })).toBeDisabled();
    await user.type(within(dialog).getByLabelText("Team repository"), "https://github.com/acme/payments-team");
    await user.click(within(dialog).getByRole("button", { name: "Join this team" }));
    expect(within(dialog).getByText("hz team join https://github.com/acme/payments-team")).toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: "Cancel" }));
    await user.selectOptions(await within(dialog).findByLabelText("Team or org layer"), "acme-payments");
    await waitFor(() => expect(calls.some((call) => call.url.includes("team.layer"))).toBe(true));
    expect(JSON.parse(localStorage.getItem("hz.onboarding") ?? "{}")).toMatchObject({ step: "team" });
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(JSON.parse(localStorage.getItem("hz.onboarding") ?? "{}")).toMatchObject({ step: "team", closed: true });
  });

  it("shows a stored team layer that is not installed as it is, and saves nothing", async () => {
    const stored = {
      section: "team",
      key: "layer",
      value: "gone-layer",
      default: null,
      source: "user",
      env: "HZ_TEAM__LAYER",
      description: "The layer plugin your team uses.",
    };
    const { calls } = mockApi({
      ...answers,
      "/api/system/config/show": { ...config, settings: [...config.settings, stored] },
    });
    const user = userEvent.setup();
    renderAt("/doctor?onboarding=");
    const dialog = await screen.findByRole("dialog", { name: "Set up hz" });
    const steps = within(dialog).getByRole("navigation", { name: "Setup steps" });
    await user.click(within(steps).getByRole("button", { name: /Your team/ }));
    const select = await within(dialog).findByLabelText("Team or org layer");
    await within(dialog).findByRole("option", { name: "gone-layer (not installed)" });
    expect(select).toHaveValue("gone-layer");
    expect(calls.some((call) => call.url.includes("team.layer"))).toBe(false);
  });

  it("walks every step to the end, meeting the first Heinzel at step 7", async () => {
    mockApi({ ...answers, "/api/heinzel/sessions": { sessions: [] } });
    const user = userEvent.setup();
    renderAt("/doctor?onboarding=");
    const dialog = await screen.findByRole("dialog", { name: "Set up hz" });
    const steps = within(dialog).getByRole("navigation", { name: "Setup steps" });
    await user.click(within(steps).getByRole("button", { name: /Meet your first Heinzelmännchen/ }));
    expect(within(dialog).getByText("Step 7 of 7")).toBeInTheDocument();
    expect(await within(dialog).findByLabelText("What do you call it?")).toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: "Back" }));
    expect(within(dialog).getByRole("heading", { name: "Notifications" })).toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: "Install the background service" })).toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: "Skip" }));
    await user.click(within(dialog).getByRole("button", { name: "Finish" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(JSON.parse(localStorage.getItem("hz.onboarding") ?? "{}")).toMatchObject({ closed: true });
  });
});

describe("runInTerminal", () => {
  it("turns control characters into spaces, so a line break can't run half a command", () => {
    const sent: string[] = [];
    connectTerminal((text) => sent.push(text));
    runInTerminal("hz team join https://github.com/acme/team");
    runInTerminal("hz heinzel new x\nrm -rf ~");
    connectTerminal(null);
    expect(sent).toEqual(["hz team join https://github.com/acme/team\r", "\u0005\u0015hz heinzel new x rm -rf ~"]);
  });
});

describe("Onboarding focus and answers", { timeout: 20_000 }, () => {
  it("saves a handle filled in the moment the form appears, and leaves the focus in its field", async () => {
    // A password manager or a fast hand: the form is on screen, React's effects have not run yet. That gap exists only
    // when React draws in its own time, as it does in a browser, so this renders without the test library's `act`.
    const setValue = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")?.set;
    const early = new MutationObserver(() => {
      const handle = document.querySelector<HTMLInputElement>('input[autocomplete="username"]');
      if (!handle) return;
      early.disconnect();
      handle.focus();
      setValue?.call(handle, "mira");
      handle.dispatchEvent(new InputEvent("input", { bubbles: true }));
    });
    early.observe(document.body, { childList: true, subtree: true });
    const { calls } = mockProfile();
    const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: 60_000 } } });
    client.setQueryData(["org", "show"], newcomer);
    const root = createRoot(document.body.appendChild(document.createElement("div")));
    const environment = globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean };
    const before = environment.IS_REACT_ACT_ENVIRONMENT;
    environment.IS_REACT_ACT_ENVIRONMENT = false;
    try {
      root.render(
        <MemoryRouter>
          <QueryClientProvider client={client}>
            <Onboarding />
          </QueryClientProvider>
        </MemoryRouter>,
      );
      const handle = await screen.findByLabelText("Handle");
      await waitFor(() => expect(handle).toHaveValue("mira"));
      await new Promise((resolve) => setTimeout(resolve, 50)); // the effects have run
      expect(handle).toHaveFocus();
      handle.blur();
      await waitFor(() =>
        expect(calls.some((call) => new URL(call.url).searchParams.get("key") === "org.handle")).toBe(true),
      );
    } finally {
      root.unmount();
      environment.IS_REACT_ACT_ENVIRONMENT = before;
    }
  });

  it.each([
    ["Name", "org.name", "Mira of Woodtown"],
    ["Handle", "org.handle", "mira"],
  ])("saves the %s that stands in the field when it is left, not the one last drawn", async (label, key, text) => {
    const { calls } = mockProfile();
    renderAt("/doctor");
    const input = await screen.findByLabelText<HTMLInputElement>(label);
    // The text is in the field, but the page has not drawn it yet: its event is still on its way.
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")?.set?.call(input, text);
    fireEvent.blur(input);
    await waitFor(() => expect(calls.some((call) => new URL(call.url).searchParams.get("key") === key)).toBe(true));
  });

  it("stays open once the first answers complete setup, and keeps Tab inside", async () => {
    mockProfile();
    const user = userEvent.setup();
    renderAt("/doctor");
    const dialog = await screen.findByRole("dialog", { name: "Set up hz" });
    await user.type(await within(dialog).findByLabelText("Handle"), "mira{Enter}");
    await user.selectOptions(await within(dialog).findByLabelText("Role"), "engineer");
    await user.click(within(dialog).getByRole("button", { name: /Use this browser's/ }));
    await waitFor(() => expect(within(dialog).getByRole("button", { name: "Next" })).toBeEnabled());
    expect(screen.getByRole("dialog", { name: "Set up hz" })).toBeInTheDocument();
    within(dialog).getByRole("heading", { name: "Who you are" }).focus();
    await user.tab({ shift: true });
    expect(dialog).toContainElement(document.activeElement as HTMLElement);
    within(dialog).getByRole("button", { name: "Next" }).focus();
    await user.tab();
    expect(dialog).toContainElement(document.activeElement as HTMLElement);
  });

  it("keeps a failed handle save visible even when the role and time zone are saved", async () => {
    mockProfile("invalid");
    const user = userEvent.setup();
    renderAt("/doctor");
    const dialog = await screen.findByRole("dialog", { name: "Set up hz" });
    await user.type(await within(dialog).findByLabelText("Handle"), "invalid{Enter}");
    await user.selectOptions(within(dialog).getByLabelText("Role"), "engineer");
    await user.click(within(dialog).getByRole("button", { name: /Use this browser's/ }));
    expect(await within(dialog).findByText("The handle could not be saved.")).toHaveAttribute("role", "alert");
    expect(within(dialog).getByRole("button", { name: "Next" })).toBeDisabled();
    await user.clear(within(dialog).getByLabelText("Handle"));
    await user.type(within(dialog).getByLabelText("Handle"), "mira{Enter}");
    await waitFor(() => expect(within(dialog).getByRole("button", { name: "Next" })).toBeEnabled());
  });

  it("saves UTC when the browser reports its zone as a bare zero offset", async () => {
    const real = Intl.DateTimeFormat().resolvedOptions();
    vi.spyOn(Intl.DateTimeFormat.prototype, "resolvedOptions").mockReturnValue({ ...real, timeZone: "+00:00" });
    const mocked = mockApi({ ...answers, "/api/org/show": newcomer });
    const user = userEvent.setup();
    renderAt("/doctor");
    const dialog = await screen.findByRole("dialog", { name: "Set up hz" });
    await user.click(await within(dialog).findByRole("button", { name: "Use this browser's: UTC" }));
    await waitFor(() => expect(mocked.calls.some((call) => call.url.includes("/system/config/set"))).toBe(true));
    const sent = mocked.calls.find((call) => call.url.includes("/system/config/set"));
    const params = new URL(sent?.url ?? "").searchParams;
    expect([params.get("key"), params.get("value")]).toEqual(["org.timezone", "UTC"]);
  });

  it("checks the persisted profile again on Finish and returns to the required step if it changed", async () => {
    let stored = profile;
    mockApi({ ...answers, "/api/org/show": () => stored });
    const user = userEvent.setup();
    renderAt("/doctor?onboarding=");
    const dialog = await screen.findByRole("dialog", { name: "Set up hz" });
    await user.click(await within(dialog).findByRole("button", { name: /Meet your first/ }));
    stored = { ...profile, handle: null, complete: false, missing: ["org.handle"] };
    await user.click(within(dialog).getByRole("button", { name: "Finish" }));
    expect(await within(dialog).findByRole("heading", { name: "Who you are" })).toHaveFocus();
    expect(loadProgress().closed).toBe(false);
  });

  it("opens profile Settings for recovery and resumes required setup on return", async () => {
    mockApi({ ...answers, "/api/org/show": newcomer });
    const user = userEvent.setup();
    renderAt("/doctor");
    await user.click(await screen.findByRole("button", { name: "Open profile settings" }));
    expect(screen.queryByRole("dialog", { name: "Set up hz" })).not.toBeInTheDocument();
    const settings = await screen.findByRole("dialog", { name: "Settings" });
    await user.click(within(settings).getByRole("button", { name: "Close settings" }));
    const dialog = await screen.findByRole("dialog", { name: "Set up hz" });
    expect(within(dialog).getByRole("heading", { name: "Who you are" })).toHaveFocus();
    expect(loadProgress().closed).toBe(false);
  });

  it("offers exactly four roles, in this order, labeled as the owner named them, and no others", async () => {
    mockApi({ ...answers, "/api/org/show": newcomer });
    renderAt("/doctor");
    const dialog = await screen.findByRole("dialog", { name: "Set up hz" });
    const role = await within(dialog).findByLabelText("Role");
    expect(
      within(role)
        .getAllByRole("option")
        .map((option) => option.textContent),
    ).toEqual([
      "not set",
      "IC - Engineer",
      "EM - Engineering Manager",
      "PM - Product Manager",
      "TPM - Program Manager",
    ]);
  });

  it("shows a saved role that is no longer offered as not set, with a prompt to choose one", async () => {
    mockApi({ ...answers, "/api/org/show": { ...newcomer, retired_role: "principal" } });
    renderAt("/doctor");
    const dialog = await screen.findByRole("dialog", { name: "Set up hz" });
    expect(await within(dialog).findByLabelText("Role")).toHaveValue("");
    expect(await within(dialog).findByText(/Your saved role "principal" is no longer offered/)).toBeInTheDocument();
  });

  it("opens Settings in place of the wizard, and Escape in a question cancels only the question", async () => {
    mockApi(answers);
    const user = userEvent.setup();
    renderAt("/doctor?onboarding=");
    const dialog = await screen.findByRole("dialog", { name: "Set up hz" });
    await user.click(within(dialog).getByRole("button", { name: /Notifications/ }));
    await user.click(within(dialog).getByRole("button", { name: "Install the background service" }));
    expect(await screen.findByRole("button", { name: "Cancel" })).toHaveFocus();
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog", { name: /Keep my Heinzelmännchen working/ })).not.toBeInTheDocument();
    expect(screen.getByRole("dialog", { name: "Set up hz" })).toBeInTheDocument();
    await waitFor(() =>
      expect(within(dialog).getByRole("button", { name: "Install the background service" })).toHaveFocus(),
    );
    await user.click(within(dialog).getByRole("button", { name: /AI access/ }));
    await user.click(within(dialog).getByRole("button", { name: "Configure model access" }));
    expect(screen.queryByRole("dialog", { name: "Set up hz" })).not.toBeInTheDocument();
    const settings = await screen.findByRole("dialog", { name: "Settings" });
    await user.click(within(settings).getByRole("button", { name: "Close settings" }));
    expect(await screen.findByRole("heading", { name: "AI access" })).toHaveFocus();
  });
});

describe("Onboarding team name", { timeout: 20_000 }, () => {
  it("suggests a short name while typing and keeps the saved override after a rename and reopen", async () => {
    let name = "";
    let shortName = "";
    const api = {
      ...answers,
      "/api/system/config/show": () => ({
        ...config,
        settings: [
          ...config.settings,
          { section: "team", key: "name", value: name || null, source: name ? "user" : "default" },
          { section: "team", key: "short_name", value: shortName || null, source: shortName ? "user" : "default" },
        ],
      }),
      "/api/system/config/set": (request: Request) => {
        const params = new URL(request.url).searchParams;
        const value = params.get("value") ?? "";
        if (params.get("key") === "team.name") name = value;
        if (params.get("key") === "team.short_name") shortName = JSON.parse(value);
        return "/tmp/x";
      },
    };
    const { calls } = mockApi(api);
    const user = userEvent.setup();
    const first = renderAt("/doctor?onboarding=");
    const dialog = await screen.findByRole("dialog", { name: "Set up hz" });
    await user.click(within(dialog).getByRole("button", { name: /Your team/ }));
    const full = await within(dialog).findByLabelText("Team name");
    const short = within(dialog).getByLabelText("Team short name");
    await user.type(full, "Design Systems");
    expect(short).toHaveAttribute("placeholder", "DS");
    expect(short).toHaveValue("");
    await user.tab();
    await waitFor(() => {
      const set = calls.find((call) => call.url.includes("/api/system/config/set") && call.url.includes("team.name"));
      expect(new URL(set?.url ?? "http://x").searchParams.get("value")).toBe("Design Systems");
    });
    await user.tab();
    expect(calls.some((call) => call.url.includes("team.short_name") && call.method === "POST")).toBe(false);
    await user.type(short, "Studio{Enter}");
    await waitFor(() => expect(shortName).toBe("Studio"));
    await user.clear(full);
    await user.type(full, "Product Studio{Enter}");
    await waitFor(() => expect(name).toBe("Product Studio"));
    expect(short).toHaveValue("Studio");

    first.unmount();
    renderAt("/doctor");
    const again = await screen.findByRole("dialog", { name: "Set up hz" });
    await userEvent.setup().click(within(again).getByRole("button", { name: /Your team/ }));
    expect(await within(again).findByLabelText("Team name")).toHaveValue("Product Studio");
    expect(within(again).getByLabelText("Team short name")).toHaveValue("Studio");
  });
});

describe("Onboarding notifications step", { timeout: 20_000 }, () => {
  const channel = (name: string, state: string, extra = {}) => ({
    name,
    state,
    detail: `${name} detail`,
    fix: null,
    command: null,
    ...extra,
  });
  const blocked = {
    notice: { id: "n1", title: "Test", body: "x", severity: "urgent" },
    native: "macOS doesn't allow Heinzel Notifier",
    pops_up: false,
    channels: [
      channel("web", "ready"),
      channel("native", "blocked", { fix: "open-settings" }),
      channel("daemon", "missing", { fix: "install-daemon", command: "hz system daemon install" }),
    ],
  };
  const idle = { installed: false, loaded: false, paused: false, jobs: 0, failing: [] };
  const open = async (extra: Record<string, unknown>) => {
    mockApi({
      ...answers,
      "/api/system/notify/list": { notices: [], waiting: 0 },
      ...extra,
    });
    const user = userEvent.setup();
    renderAt("/doctor?onboarding=");
    const dialog = await screen.findByRole("dialog", { name: "Set up hz" });
    await user.click(within(dialog).getByRole("button", { name: /Notifications/ }));
    return { user, dialog };
  };

  it("guides iPhone tabs to the Home Screen without offering server installation or an ineffective permission button", async () => {
    vi.spyOn(navigator, "userAgent", "get").mockReturnValue("Mozilla/5.0 (iPhone) AppleWebKit/605.1.15");
    const { user, dialog } = await open({ "/api/system/notify/test": blocked });
    expect(within(dialog).getByRole("button", { name: "Allow notifications" })).toBeDisabled();
    expect(within(dialog).getByText(/Add to Home Screen/)).toBeInTheDocument();
    expect(within(dialog).queryByRole("button", { name: "Install the background service" })).not.toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: "Send a test notice" }));
    const result = await within(dialog).findByRole("region", { name: "How the test went" });
    expect(result).not.toHaveTextContent(/macOS|native detail/);
  });

  it("shows how each way of reaching you stands after the test notice, with its fix", async () => {
    const { user, dialog } = await open({
      "/api/system/notify/test": { status: 503, body: blocked },
      "/api/system/daemon/status": idle,
    });
    await user.click(within(dialog).getByRole("button", { name: "Send a test notice" }));
    const result = await within(dialog).findByRole("region", { name: "How the test went" });
    expect(within(result).getByText(/native detail/)).toBeInTheDocument();
    expect(within(result).getByRole("button", { name: "Install background service" })).toBeInTheDocument();
  });

  it("says why the test notice failed", async () => {
    const { user, dialog } = await open({
      "/api/system/notify/test": { status: 400, body: { error: "Notifications are off" } },
      "/api/system/daemon/status": idle,
    });
    await user.click(within(dialog).getByRole("button", { name: "Send a test notice" }));
    expect(await within(dialog).findByText(/Notifications are off/)).toHaveAttribute("role", "alert");
  });

  it("installs the daemon in the app, asking first and showing the steps, never typing into the terminal", async () => {
    const sent: string[] = [];
    connectTerminal((text) => sent.push(text));
    const { user, dialog } = await open({
      "/api/system/daemon/status": idle,
      "/api/stream/system/daemon/install": () =>
        eventStream(
          [
            ["phase", { id: "unit", label: "Writing the service definition", state: "pending" }],
            ["phase", { id: "unit", label: "Writing the service definition", state: "done" }],
          ],
          {},
        ),
    });
    await user.click(within(dialog).getByRole("button", { name: "Install the background service" }));
    const confirm = await screen.findByRole("dialog", { name: /Keep my Heinzelmännchen working/ });
    expect(confirm).not.toHaveTextContent("hz system daemon install"); // Expert mode only
    await user.click(within(confirm).getByRole("button", { name: "Install background service" }));
    expect(await screen.findByText(/Installed\. It starts within a few seconds/)).toBeInTheDocument();
    expect(sent).toEqual([]);
    expect(screen.getByRole("dialog", { name: "Set up hz" })).toBeInTheDocument();
    connectTerminal(null);
  });

  it("says the daemon is installed and running, or installed but not running", async () => {
    const running = await open({
      "/api/system/daemon/status": { ...idle, installed: true, loaded: true },
    });
    expect(await within(running.dialog).findByText("Background service installed and running")).toBeInTheDocument();
    expect(
      within(running.dialog).queryByRole("button", { name: "Install the background service" }),
    ).not.toBeInTheDocument();
  });

  it("says when the daemon is installed but not running", async () => {
    const { dialog } = await open({ "/api/system/daemon/status": { ...idle, installed: true } });
    expect(await within(dialog).findByText(/Installed, but not running yet/)).toBeInTheDocument();
  });
});

describe("Onboarding step 7", { timeout: 20_000 }, () => {
  it("is Meet your first Heinzelmännchen, one first start with the chat's form", async () => {
    mockApi({ ...answers, "/api/heinzel/sessions": { sessions: [] } });
    const user = userEvent.setup();
    renderAt("/doctor?onboarding=");
    const dialog = await screen.findByRole("dialog", { name: "Set up hz" });
    const steps = within(dialog).getByRole("navigation", { name: "Setup steps" });
    await user.click(within(steps).getByRole("button", { name: /Meet your first Heinzelmännchen/ }));
    expect(await within(dialog).findByRole("heading", { name: "Meet your first Heinzelmännchen" })).toBeInTheDocument();
    expect(within(dialog).getByLabelText("What do you call it?")).toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: "Surprise me" })).toBeInTheDocument();
    expect(within(dialog).queryByLabelText("Or in one sentence")).not.toBeInTheDocument();
  });

  it("offers the small model of this Mac in the AI step, with its size, and fetches nothing without the press", async () => {
    const open = {
      title: "Small open model",
      model: "Larch 2B",
      good_for: "Headings.",
      licence: "Apache-2.0",
      page: "https://models.fixture.net/larch",
      size: 2_147_000_000,
      stage: "absent",
      got: 0,
      seconds_left: null,
      problem: "",
      metered: false,
      at_once: 1,
      letters: 6000,
    };
    const { calls } = mockApi({
      ...answers,
      "/api/ai/on-this-mac": { on: true, ready: false, says: "Not downloaded.", apple: null, open },
    });
    const user = userEvent.setup();
    renderAt("/doctor?onboarding=");
    const dialog = await screen.findByRole("dialog", { name: "Set up hz" });
    const steps = within(dialog).getByRole("navigation", { name: "Setup steps" });
    await user.click(within(steps).getByRole("button", { name: /AI access/ }));
    const offer = await within(dialog).findByRole("region", { name: "Small open model" });
    expect(offer).toHaveTextContent("2.1 GB");
    expect(within(offer).getByRole("button", { name: /Download/ })).toBeEnabled();
    await user.click(within(dialog).getByRole("button", { name: "Skip" }));
    expect(calls.some((call) => call.url.includes("fetch-model"))).toBe(false);
  });
});
