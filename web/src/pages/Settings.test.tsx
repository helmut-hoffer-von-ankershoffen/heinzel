import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { expert, shell } from "@/test/fixtures";
import { expectAccessible, mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";

describe("Settings dialog", () => {
  it("opens over the screen with a module's settings, each with its control", async () => {
    mockApi(shell);
    const { container } = renderAt("/?settings=files");
    const dialog = await screen.findByRole("dialog", { name: "Settings" });
    expect(await within(dialog).findByLabelText("Log level")).toHaveValue("INFO");
    await expectAccessible(container);
  });

  it("switches expert mode with the same operations as the CLI, and the navigation follows", async () => {
    const { calls } = mockApi({ ...shell, "/api/system/expert/on": expert });
    const user = userEvent.setup();
    const { container } = renderAt("/?settings=hz");
    const toggle = await screen.findByRole("switch", { name: "Expert mode" });
    await waitFor(() => expect(toggle).toBeEnabled());
    expect(toggle).toHaveAttribute("aria-checked", "false");
    const navigation = screen.getByRole("navigation", { name: "Main" });
    expect(within(navigation).queryByRole("link", { name: "Workflow" })).not.toBeInTheDocument();
    await user.click(toggle);
    await waitFor(() => expect(toggle).toHaveAttribute("aria-checked", "true"));
    expect(calls.some((call) => call.method === "POST" && call.url.endsWith("/api/system/expert/on"))).toBe(true);
    expect(within(navigation).getByRole("link", { name: "Workflow" })).toBeInTheDocument();
    expect(screen.getByText(/^On: the navigation/)).toBeInTheDocument();
    await expectAccessible(container);
  });

  it("searches across every module", async () => {
    mockApi(shell);
    const user = userEvent.setup();
    renderAt("/?settings=hz");
    const dialog = await screen.findByRole("dialog", { name: "Settings" });
    await user.type(await within(dialog).findByRole("searchbox"), "ask_max");
    expect(await within(dialog).findByRole("heading", { name: "Runner" })).toBeInTheDocument();
    expect(within(dialog).queryByText("[system.runner]")).not.toBeInTheDocument();
    expect(within(dialog).queryByLabelText("Log level")).not.toBeInTheDocument();
  });

  it("uses a readable heading instead of exposing a TOML section marker", async () => {
    mockApi({
      ...shell,
      "/api/system/config/show": {
        ...shell["/api/system/config/show"],
        settings: shell["/api/system/config/show"].settings.map((setting) =>
          setting.section === "system.runner" ? { ...setting, section_title: "[system.runner]" } : setting,
        ),
      },
    });
    const user = userEvent.setup();
    renderAt("/?settings=ai");

    const dialog = await screen.findByRole("dialog", { name: "Settings" });
    expect(await within(dialog).findByRole("heading", { name: "Answer budget" })).toBeInTheDocument();
    expect(within(dialog).queryByText("Configuration section:")).not.toBeInTheDocument();
    expect(within(dialog).queryByText("[system.runner]")).not.toBeInTheDocument();
    expect(within(dialog).queryByRole("heading", { name: "[system.runner]" })).not.toBeInTheDocument();
    await user.type(within(dialog).getByRole("searchbox"), "ask_max");
    expect(within(dialog).queryByText("[system.runner]")).not.toBeInTheDocument();
  });

  it("opens searching from an older /settings?q= link", async () => {
    mockApi(shell);
    renderAt("/settings?q=ask_max_usd");
    const dialog = await screen.findByRole("dialog", { name: "Settings" });
    expect(await within(dialog).findByRole("heading", { name: "Runner" })).toBeInTheDocument();
  });

  it("shows a suggestion for a profile with only a full team name and saves or resets an override", async () => {
    const config = shell["/api/system/config/show"];
    let shortName: string | null = null;
    const { calls } = mockApi({
      ...shell,
      "/api/system/config/show": () => ({
        ...config,
        settings: [
          ...config.settings,
          { section: "team", key: "name", value: "Design Systems", source: "user", description: "Team name." },
          {
            section: "team",
            key: "short_name",
            value: shortName,
            source: shortName === null ? "default" : "user",
            description: "A compact team label.",
            json_schema: { title: "Team short name", type: "string", "x-live": true },
          },
        ],
      }),
      "/api/system/config/set": (request: Request) => {
        const params = new URL(request.url).searchParams;
        expect(params.get("key")).toBe("team.short_name");
        shortName = JSON.parse(params.get("value") ?? "null");
        return "/tmp/x";
      },
      "/api/system/config/unset": () => {
        shortName = null;
        return "/tmp/x";
      },
    });
    const user = userEvent.setup();
    renderAt("/?settings=team");
    const dialog = await screen.findByRole("dialog", { name: "Settings" });
    const short = await within(dialog).findByLabelText("Team short name");
    expect(short).toHaveAttribute("placeholder", "DS");
    expect(short).toHaveValue("");
    expect(calls.some((call) => call.url.includes("/api/system/config/set"))).toBe(false);

    await user.type(short, "2026{Enter}");
    await waitFor(() => expect(shortName).toBe("2026"));
    const row = within(short.closest("li") as HTMLLIElement);
    await user.click(await row.findByRole("button", { name: "Reset" }));
    await waitFor(() => expect(short).toHaveValue(""));
    expect(short).toHaveAttribute("placeholder", "DS");
  });

  it("has a Browser section whose link switch lives in the desktop app: on by default, live, read back from it", async () => {
    mockApi(shell);
    let stored = true;
    const linkMode = vi.fn(async (value?: boolean) => {
      if (typeof value === "boolean") stored = value;
      return stored;
    });
    Object.defineProperty(window, "heinzelDesktop", { value: { linkMode }, configurable: true });
    const user = userEvent.setup();
    renderAt("/?settings=browser");
    const toggle = await screen.findByRole("switch", { name: "Open links in the built-in browser" });
    await waitFor(() => expect(toggle).toHaveAttribute("aria-checked", "true"));
    await user.click(toggle);
    await waitFor(() => expect(toggle).toHaveAttribute("aria-checked", "false"));
    expect(linkMode).toHaveBeenLastCalledWith(false);
    expect(localStorage.getItem("hz.links-in-browser")).toBeNull();
    await user.click(toggle);
    await waitFor(() => expect(linkMode).toHaveBeenLastCalledWith(true));
    Reflect.deleteProperty(window, "heinzelDesktop");
  });

  it("says in the web app that the browser setting needs the desktop app", async () => {
    mockApi(shell);
    renderAt("/?settings=browser");
    expect(await screen.findByText(/built-in browser is part of the desktop app/)).toBeVisible();
    expect(screen.queryByRole("switch", { name: "Open links in the built-in browser" })).toBeNull();
  });
});
