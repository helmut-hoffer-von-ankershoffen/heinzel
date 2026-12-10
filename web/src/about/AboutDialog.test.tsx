import { execFileSync } from "node:child_process";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { StrictMode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { recordSurface } from "@/lib/surfaceDiagnostics";
import { zoneDateTime } from "@/lib/zoneTime";
import { AboutDialog, clientHere, desktopApp, detailsText } from "./AboutDialog";
import { MENU_EVENT, requestMenuAction } from "./menu";

const info = {
  version: "1.2.3",
  installed: "2026-11-08T05:31:00Z",
  repository: "https://github.com/helmut-hoffer-von-ankershoffen/heinzel",
  python_version: "3.14.1",
  python_executable: "/py",
  platform: "macOS",
  installation: "uv tool",
  latest_release: null,
  plugins: [
    { name: "heinzel-a", version: "0.4.0", source: "PyPI", repository: null, installed: "2026-11-01T09:05:00Z" },
    {
      name: "heinzel-b",
      version: "0.4.0",
      source: "git",
      repository: "https://github.com/helmut-hoffer-von-ankershoffen/heinzel-b",
      installed: null,
    },
  ],
};

let current: unknown = info;
let observation:
  | { web: { version: string }; installed: { version: string | null }; machine?: Record<string, unknown> }
  | undefined;
vi.mock("@/api/queries", () => ({
  useInfo: () => ({ data: current, isError: false }),
  useWorkspaceVersion: () => ({ data: observation }),
}));

const show = () =>
  render(
    <QueryClientProvider client={new QueryClient()}>
      <StrictMode>
        <AboutDialog />
      </StrictMode>
    </QueryClientProvider>,
  );

afterEach(() => {
  vi.restoreAllMocks();
  current = info;
  observation = undefined;
});

describe("About dialog", () => {
  it.each(["0.9.58", "0.9.57", null, "Unknown"])(
    "compares installed Core %s with the answering workspace",
    (installed) => {
      observation = { web: { version: "0.9.58" }, installed: { version: installed } };
      show();
      act(() => requestMenuAction("about"));
      const dialog = within(screen.getByRole("dialog"));
      expect(dialog.getByText("Version", { selector: "dt" }).nextSibling).toHaveTextContent("hz 0.9.58");
      if (installed === "0.9.57") {
        expect(dialog.getByText("Installed version").nextSibling).toHaveTextContent("0.9.57");
      } else {
        expect(dialog.queryByText("Installed version")).toBeNull();
      }
    },
  );

  it("shows the workspace computer's facts, and what could not be read as not available", () => {
    observation = {
      web: { version: "1.2.3" },
      installed: { version: "1.2.3" },
      machine: {
        os_name: "macOS",
        os_version: "27.0.1",
        os_build: "26A434",
        architecture: "arm64",
        cpu_cores: 8,
        memory_total: 17_179_869_184,
        memory_available: 5_200_000_000,
        disk_total: 494_000_000_000,
        disk_free: 212_000_000_000,
        load_1m: null,
        install_dir: "~/.local/share/uv/tools/heinzel",
      },
    };
    show();
    act(() => requestMenuAction("about"));
    const dialog = within(screen.getByRole("dialog"));
    const value = (label: string) => dialog.getByText(label, { selector: "dt" }).nextSibling?.textContent;
    expect(value("Operating system")).toBe("macOS 27.0.1 (26A434)");
    expect(value("Directory")).toBe("~/.local/share/uv/tools/heinzel");
    expect(value("Processor")).toBe("arm64 · 8 cores");
    expect(value("Memory")).toBe("5.2 GB free of 17 GB");
    expect(value("Disk")).toBe("212 GB free of 494 GB");
    expect(value("Load")).toBe("Not available");
    expect(dialog.queryByText("Platform", { selector: "dt" })).toBeNull();
  });

  it("keeps the platform and shows no machine rows for a server that reports none", () => {
    observation = { web: { version: "1.2.3" }, installed: { version: "1.2.3" } };
    show();
    act(() => requestMenuAction("about"));
    const dialog = within(screen.getByRole("dialog"));
    expect(dialog.getByText("Platform", { selector: "dt" })).toBeInTheDocument();
    for (const label of ["Directory", "Processor", "Memory", "Disk", "Load"])
      expect(dialog.queryByText(label, { selector: "dt" })).toBeNull();
  });

  it("acknowledges the native request only while mounted, including when About is already open", () => {
    const request = () => window.dispatchEvent(new CustomEvent(MENU_EVENT, { detail: "about", cancelable: true }));
    expect(request()).toBe(true);
    const view = show();
    act(() => expect(request()).toBe(false));
    const dialog = screen.getByRole("dialog");
    expect(within(dialog).getByRole("button", { name: "Close" })).toHaveFocus();
    act(() => expect(request()).toBe(false));
    expect(screen.getByRole("dialog")).toBe(dialog);
    view.unmount();
    expect(request()).toBe(true);
  });

  it("only exposes native About details to the owned desktop frame", () => {
    // The focused web lane owns the About surface and can run this dependency-free IPC suite with its pinned Node.
    const suite = resolve(dirname(fileURLToPath(import.meta.url)), "../../../desktop/test/lifecycle-ipc.test.js");
    execFileSync(process.execPath, ["--test", suite], { encoding: "utf8", timeout: 3_000 });
  });

  it("says so when no plugin is installed", () => {
    current = { ...info, plugins: [] };
    show();
    act(() => requestMenuAction("about"));
    expect(screen.getByText("No plugins installed.")).toBeInTheDocument();
  });

  it("shows one row per plugin, many or long-named, in cells that break instead of overflowing", () => {
    const long = `heinzel-${"x".repeat(200)}`;
    current = {
      ...info,
      plugins: [
        { name: long, version: "1.0.0", source: "path", repository: null },
        ...Array.from({ length: 40 }, (_, i) => ({
          name: `heinzel-p${i}`,
          version: "0.1.0",
          source: "PyPI",
          repository: null,
        })),
      ],
    };
    show();
    act(() => requestMenuAction("about"));
    expect(screen.getAllByRole("row")).toHaveLength(42);
    expect(screen.getByRole("cell", { name: long })).toHaveClass("break-all");
  });

  it("shows the team of Heinzelmännchen as the logo, not a single one", () => {
    show();
    act(() => requestMenuAction("about"));
    const dialog = screen.getByRole("dialog", { name: "Heinzelmännchen" });
    const logo = within(dialog).getByRole("img", { name: "Heinzelmännchen" });
    expect(within(logo).getByTestId("heinzel-swarm")).toHaveClass("size-12");
    // The swarm draws `overflow-visible`; the header slot clips it to its 48px, as the single mascot was.
    expect(logo).toHaveClass("size-12", "overflow-hidden");
    expect(logo).not.toHaveClass("overflow-visible");
    expect(logo.querySelector("[data-view]")).toBeNull();
  });

  it("names the installed desktop app's variant, Native or Electron, with its version and path", () => {
    const native = { path: "/Applications/Heinzelmaennchen.app", variant: "native", version: "0.9.53" };
    expect(desktopApp({ ...info, desktop_app: native } as never, null)).toEqual({
      name: "Native app 0.9.53",
      path: "/Applications/Heinzelmaennchen.app",
    });
    const electron = { ...native, variant: "electron" };
    expect(desktopApp({ ...info, desktop_app: electron } as never, null)?.name).toBe("Electron app 0.9.53");
    expect(desktopApp({ ...info, desktop_app: { ...native, variant: null } } as never, null)?.name).toBe(
      "Desktop app 0.9.53",
    );
    expect(desktopApp(info as never, null)).toBeNull();
  });

  it("tells which client shows the page from the bridge it injects", () => {
    const about = () => Promise.resolve({ version: "1", path: "/A" });
    expect(clientHere(undefined)).toBe("browser");
    expect(clientHere({})).toBe("native");
    expect(clientHere({ about })).toBe("electron");
    expect(clientHere({ about, workspaceAudio: false })).toBe("native");
    expect(clientHere({ about, clientFlavor: "native" })).toBe("native");
    expect(clientHere({ remoteWorkspace: true, clientFlavor: "native" })).toBe("native");
    expect(clientHere({ remoteWorkspace: true, clientFlavor: "electron" })).toBe("electron");
    expect(clientHere({ clientFlavor: "electron" })).toBe("electron");
  });

  it("keeps the installed Native host separate from the remote Electron client and its OS", async () => {
    current = {
      ...info,
      desktop_app: { path: "/Applications/Heinzelmaennchen.app", variant: "native", version: "0.9.53" },
    };
    vi.stubGlobal("heinzelDesktop", { remoteWorkspace: true, clientFlavor: "electron", clientOS: "Windows" });
    try {
      show();
      act(() => requestMenuAction("about"));
      const dialog = await screen.findByRole("dialog");
      expect(within(dialog).getByText("Native app 0.9.53")).toBeInTheDocument();
      expect(within(dialog).getByText("/Applications/Heinzelmaennchen.app")).toBeInTheDocument();
      expect(within(dialog).getByText("Type").nextSibling).toHaveTextContent("Electron");
      expect(within(dialog).getByText("Operating system").nextSibling).toHaveTextContent("Windows");
      expect(within(dialog).getByText("Platform").nextSibling).toHaveTextContent("macOS");
      expect(within(dialog).queryByText("Location")).toBeNull();
      expect(detailsText(info as never, null)).toContain(
        "application type Electron\napplication operating system Windows",
      );
    } finally {
      Reflect.deleteProperty(window, "heinzelDesktop");
    }
  });

  it("lists the installed desktop app under Application; Workspace shows only the hz side", async () => {
    current = {
      ...info,
      desktop_app: { path: "/Applications/Heinzelmaennchen.app", variant: "native", version: "0.9.53" },
    };
    for (const bridge of [undefined, { remoteWorkspace: true, clientFlavor: "electron", clientOS: "Windows" }]) {
      if (bridge) vi.stubGlobal("heinzelDesktop", bridge);
      try {
        const view = show();
        act(() => requestMenuAction("about"));
        const dialog = await screen.findByRole("dialog");
        const application = dialog.querySelector('[data-hz-about-section="application"]') as HTMLElement;
        const workspace = dialog.querySelector('[data-hz-about-section="workspace"]') as HTMLElement;
        expect(within(application).getByText("Native app 0.9.53")).toBeInTheDocument();
        expect(within(application).getByText("Desktop app")).toBeInTheDocument();
        expect(within(workspace).queryByText("Desktop app")).toBeNull();
        expect(within(workspace).queryByText("Native app 0.9.53")).toBeNull();
        expect(within(dialog).getByRole("heading", { name: "Workspace" })).toBeInTheDocument();
        expect(within(dialog).queryByText(/Backend/)).toBeNull();
        view.unmount();
      } finally {
        Reflect.deleteProperty(window, "heinzelDesktop");
      }
    }
  });

  it("gives the hz --version lines plus daemon, and the desktop app when there is one", () => {
    const text = detailsText(info as never, { version: "0.9.29", path: "/Applications/H.app" });
    expect(text).toContain("hz 1.2.3\n");
    expect(text).toContain("installation uv tool (installed 2026-11-08T05:31:00Z)");
    expect(text).toContain("background service running 1.2.3");
    expect(text).toContain("desktop Electron app 0.9.29 /Applications/H.app");
    expect(text).toContain("client Browser");
    expect(text).toContain("plugin heinzel-b 0.4.0 git");
  });

  it("labels local Native About details when the backend has no desktop app metadata", async () => {
    const about = async () => ({ version: "0.9.53", path: "/Applications/Heinzelmaennchen.app" });
    vi.stubGlobal("heinzelDesktop", { about, clientFlavor: "native" });
    try {
      show();
      act(() => requestMenuAction("about"));
      const dialog = await screen.findByRole("dialog");
      expect(await within(dialog).findByText("0.9.53")).toBeInTheDocument();
      expect(within(dialog).getByText("Type").nextSibling).toHaveTextContent("Native");
      expect(within(dialog).getByText("Location").nextSibling).toHaveTextContent("/Applications/Heinzelmaennchen.app");
      expect(within(dialog).queryByText("Desktop app")).toBeNull();
      expect(detailsText(info as never, await about())).toContain("desktop Native app 0.9.53");
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it("shows the Electron application's own version, location and OS when workspace metadata is unavailable", async () => {
    current = null;
    const about = async () => ({ version: "2.1.0", path: "/opt/heinzel/Heinzel", operatingSystem: "Linux 6.8" });
    vi.stubGlobal("heinzelDesktop", { clientFlavor: "electron", about });
    show();
    act(() => requestMenuAction("about"));
    expect(await screen.findByText("2.1.0")).toBeVisible();
    expect(screen.getByText("Type").nextSibling).toHaveTextContent("Electron");
    expect(screen.getByText("Operating system").nextSibling).toHaveTextContent("Linux 6.8");
    expect(screen.getByText("Location").nextSibling).toHaveTextContent("/opt/heinzel/Heinzel");
  });

  it("includes the loaded entrypoint and safe surface snapshot separately from backend version", () => {
    const text = detailsText(
      info as never,
      { version: "0.9.29", path: "/Applications/H.app" },
      "/assets/index-old.js",
      ["browser surface: overlay; bridge: ok; native last sample: unavailable"],
    );
    expect(text).toContain("hz 1.2.3");
    expect(text).toContain("desktop Electron app 0.9.29");
    expect(text).toContain("loaded frontend entrypoint /assets/index-old.js");
    expect(text).toContain("browser surface: overlay");
  });

  it("copies the latest surface sample after About has opened", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    recordSurface("browser", "layout requested", "ok", { focused: true, visible: true, status: "ready" });
    show();
    act(() => requestMenuAction("about"));
    recordSurface("browser", "overlay", "ok", { focused: true, visible: false, status: "ready" });
    await userEvent.click(screen.getByRole("button", { name: /copy details/i }));
    expect(writeText).toHaveBeenCalledWith(expect.stringContaining("before overlay: layout requested"));
    expect(writeText).toHaveBeenCalledWith(expect.stringContaining("view-visible=false"));
  });

  it("opens on the about menu action, shows the plugin table and copies the details", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    show();
    expect(screen.queryByRole("dialog")).toBeNull();
    act(() => requestMenuAction("about"));
    const dialog = screen.getByRole("dialog", { name: "Heinzelmännchen" });
    expect(dialog).toHaveAttribute("data-hz-about-dialog", "");
    expect(within(dialog).getByRole("link", { name: /release/i })).toHaveAttribute(
      "href",
      `${info.repository}/releases/tag/v${info.version}`,
    );
    expect(within(dialog).getByRole("link", { name: "Source repository" })).toHaveAttribute("href", info.repository);
    expect(screen.getByRole("cell", { name: "heinzel-b" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /copy details/i }));
    expect(writeText).toHaveBeenCalledWith(expect.stringContaining("plugin heinzel-a 0.4.0 PyPI"));
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("contains forward and backward keyboard focus and restores its opener on Escape", async () => {
    const user = userEvent.setup();
    const opener = document.createElement("button");
    opener.textContent = "Open About";
    document.body.prepend(opener);
    const showModal = vi.spyOn(HTMLDialogElement.prototype, "showModal");
    try {
      show();
      opener.focus();
      act(() => requestMenuAction("about"));
      const dialog = screen.getByRole("dialog", { name: "Heinzelmännchen" });
      expect(showModal).toHaveBeenCalledOnce();
      expect(dialog).toHaveAttribute("open");
      const close = within(dialog).getByRole("button", { name: "Close" });
      expect(close).toHaveFocus();
      await user.tab();
      expect(within(dialog).getByRole("button", { name: "Copy details" })).toHaveFocus();
      await user.tab({ shift: true });
      expect(close).toHaveFocus();
      await user.tab({ shift: true });
      expect(within(dialog).getByRole("link", { name: "Source repository" })).toHaveFocus();
      await user.keyboard("{Escape}");
      expect(screen.queryByRole("dialog")).toBeNull();
      expect(opener).toHaveFocus();
    } finally {
      opener.remove();
    }
  });

  it("skips unavailable controls and restores focus after native cancellation", async () => {
    const user = userEvent.setup();
    current = null;
    const opener = document.createElement("button");
    document.body.prepend(opener);
    try {
      show();
      opener.focus();
      act(() => requestMenuAction("about"));
      const dialog = screen.getByRole("dialog");
      expect(within(dialog).getByRole("button", { name: "Copy details" })).toBeDisabled();
      await user.tab();
      expect(within(dialog).getByRole("link", { name: "Source repository" })).toHaveFocus();
      fireEvent(dialog, new Event("cancel", { bubbles: false, cancelable: true }));
      expect(screen.queryByRole("dialog")).toBeNull();
      expect(opener).toHaveFocus();
    } finally {
      opener.remove();
    }
  });

  it("restores connected focus on unmount and leaves existing background inertness intact", () => {
    const opener = document.createElement("button");
    const background = document.createElement("section");
    background.setAttribute("inert", "");
    document.body.prepend(opener, background);
    try {
      const mounted = show();
      opener.focus();
      act(() => requestMenuAction("about"));
      expect(background).toHaveAttribute("inert");
      mounted.unmount();
      expect(opener).toHaveFocus();
      expect(background).toHaveAttribute("inert");
    } finally {
      opener.remove();
      background.remove();
    }
  });

  it("shows versions with their dates, a first-party chip, and nothing for an unknown date", () => {
    show();
    act(() => requestMenuAction("about"));
    expect(screen.getByText(`Installed ${zoneDateTime(new Date(info.installed))}`)).toBeInTheDocument();
    const rows = screen.getAllByRole("row");
    const installed = zoneDateTime(new Date("2026-11-01T09:05:00Z"));
    expect(within(rows[1] as HTMLElement).getByText(installed)).toBeInTheDocument();
    expect(within(rows[2] as HTMLElement).getByText("first-party")).toBeInTheDocument();
    expect(within(rows[2] as HTMLElement).queryByText(/unknown|Nov/)).toBeNull();
  });

  it("gives no first-party tag to a local install whose metadata names the maintainer's repository", () => {
    const from = "/srv/example (commit 0123456)";
    current = { ...info, plugins: [{ ...info.plugins[1], installed_from: from }] };
    show();
    act(() => requestMenuAction("about"));
    expect(screen.queryByText("first-party")).toBeNull();
    expect(detailsText(current as never, null)).toContain("plugin heinzel-b 0.4.0 git …/example (commit 0123456)");
    expect(detailsText(current as never, null)).not.toContain("heinzel-b 0.4.0 git https");
  });

  it("pins the first-party tag to the right edge of the Source column, after the source on the left", () => {
    show();
    act(() => requestMenuAction("about"));
    const tag = within(screen.getAllByRole("row")[2] as HTMLElement).getByText("first-party");
    const cell = tag.parentElement as HTMLElement;
    expect(cell.className).toContain("justify-between");
    expect(cell.firstElementChild).toHaveTextContent("git");
    expect(cell.lastElementChild).toBe(tag);
    expect(tag.className).toContain("shrink-0");
    expect(tag.className).not.toContain("ml-1");
  });

  it("keeps older date-only installation values as calendar days without inventing a time", () => {
    current = { ...info, installed: "2026-11-08", plugins: [{ ...info.plugins[0], installed: "2026-11-01" }] };
    show();
    act(() => requestMenuAction("about"));
    const day = (value: string) =>
      new Date(`${value}T00:00:00Z`).toLocaleDateString(undefined, {
        year: "numeric",
        month: "short",
        day: "numeric",
        timeZone: "UTC",
      });
    expect(screen.getByText(`Installed ${day("2026-11-08")}`)).toBeInTheDocument();
    expect(within(screen.getAllByRole("row")[1] as HTMLElement).getByText(day("2026-11-01"))).toBeInTheDocument();
  });
});
