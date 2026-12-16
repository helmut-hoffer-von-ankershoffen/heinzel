import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, useLocation } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { SchemaSettingInfo } from "@/api/client";
import { Providers, queryClient } from "@/app/providers";
import { edgeToday, offeredChannels, saveFailed, staysLine } from "@/features/runtime/updates/channel";
import { PaneChannel } from "@/features/runtime/updates/PaneChannel";
import { expectAccessible, mockApi } from "@/test/render";
import { Row } from "./SettingControls";
import { PAGES, settingPage } from "./settingsSections";

afterEach(() => vi.unstubAllGlobals());

const EDGE_UPDATES =
  "On Edge, Heinzelmännchen installs new release candidates by itself once they have passed their acceptance tests and are old enough, at most one an hour. The desktop app does not update by itself on Edge: you update it in the Updates pane.";

function Where() {
  const location = useLocation();
  return <p data-testid="where">{`${location.pathname}${location.search}`}</p>;
}

const channelSetting = (value: string | null, source = "default"): SchemaSettingInfo =>
  ({
    section: "hz",
    key: "update_channel",
    value,
    default: "stable",
    source,
    env: "HZ_UPDATE_CHANNEL",
    description: "What updating moves to.",
    json_schema: {
      type: "string",
      enum: ["stable", "edge", "main"],
      title: "Update channel",
      "x-live": true,
    },
  }) as unknown as SchemaSettingInfo;

const report = (channel: string, edge: string | null, candidate: boolean, installed = "0.9.92") => ({
  channel,
  changed: false,
  statement: "",
  edge,
  edge_candidate: candidate,
  installed,
  installed_candidate: installed.includes("rc"),
});

function show(
  setting: SchemaSettingInfo,
  set: (request: Request) => unknown = () => "/config.toml",
  channel = report("stable", "0.9.94", false),
) {
  sessionStorage.setItem("hz.token", "test-token");
  const api = mockApi({
    "/api/system/channel": channel,
    "/api/system/config/set": set,
    "/api/system/config/show": { files: [], settings: [setting] },
  });
  const view = render(
    <Providers client={queryClient()}>
      <MemoryRouter>
        <ul>
          <Row setting={setting} />
        </ul>
      </MemoryRouter>
    </Providers>,
  );
  const saves = () =>
    api.calls
      .filter((call) => new URL(call.url).pathname === "/api/system/config/set")
      .map((call) => Object.fromEntries(new URL(call.url).searchParams));
  return { ...view, saves };
}

describe("channel words", () => {
  it("offers Stable and Edge, Main only to someone already on it, and only what the schema allows", () => {
    expect(offeredChannels("stable", ["stable", "edge", "main"])).toEqual(["stable", "edge"]);
    expect(offeredChannels("main", ["stable", "edge", "main"])).toEqual(["stable", "edge", "main"]);
    expect(offeredChannels("stable", ["stable"])).toEqual(["stable"]);
    expect(offeredChannels("bogus")).toEqual(["stable", "edge"]);
  });

  it("says what Edge takes today, also before any release candidate exists", () => {
    expect(edgeToday(undefined)).toBeNull();
    expect(edgeToday({ edge: "0.9.95rc1", edge_candidate: true })).toBe("Edge today: release candidate 0.9.95rc1.");
    expect(edgeToday({ edge: "0.9.94", edge_candidate: false })).toBe(
      "Edge today: the newest release, 0.9.94; no newer release candidate.",
    );
    expect(edgeToday({ edge: null, edge_candidate: false })).toBe("Edge today: couldn't check right now.");
  });

  it("says a failed save in one plain sentence that nothing changed", () => {
    expect(saveFailed(new Error("disk full"))).toBe("Couldn't save the update channel: disk full. Nothing changed.");
    expect(saveFailed(new Error("Disk full."))).toBe("Couldn't save the update channel: Disk full. Nothing changed.");
  });

  it("says on Stable that an installed release candidate stays and nothing is downgraded", () => {
    const stays = "You have release candidate 0.9.95rc1. It stays until Stable is as new; nothing is downgraded.";
    expect(staysLine("stable", { installed: "0.9.95rc1", installed_candidate: true })).toBe(stays);
    expect(staysLine("edge", { installed: "0.9.95rc1", installed_candidate: true })).toBeNull();
    expect(staysLine("stable", { installed: "0.9.94", installed_candidate: false })).toBeNull();
  });

  it("lives on the Updates page of Settings", () => {
    expect(settingPage("hz", "update_channel", PAGES)?.id).toBe("updates");
  });
});

describe("UpdateChannelRow", () => {
  it("shows Stable chosen by default and saves nothing by being shown", async () => {
    const { container, saves } = show(channelSetting("stable"));
    const group = screen.getByRole("radiogroup", { name: "Update channel" });
    expect(within(group).getByRole("radio", { name: "Stable" })).toHaveAttribute("aria-checked", "true");
    expect(within(group).getByRole("radio", { name: "Edge" })).toHaveAttribute("aria-checked", "false");
    expect(within(group).queryByRole("radio", { name: "Main branch" })).not.toBeInTheDocument();
    expect(
      screen.getByText(
        "Edge also takes release candidates and edge plugins before the full tests; you can switch back any time.",
      ),
    ).toBeVisible();
    expect(
      await screen.findByText("Edge today: the newest release, 0.9.94; no newer release candidate."),
    ).toBeVisible();
    expect(screen.getByText(/Going back to Stable never downgrades/)).toBeVisible();
    expect(saves()).toEqual([]);
    await expectAccessible(container);
  });

  it.each([["bogus"], [null]])("shows Stable for a saved value it does not know (%s)", (value) => {
    show(channelSetting(value));
    expect(screen.getByRole("radio", { name: "Stable" })).toHaveAttribute("aria-checked", "true");
    expect(screen.getByRole("radio", { name: "Edge" })).toHaveAttribute("aria-checked", "false");
  });

  it("on Stable with a release candidate installed, says it stays", async () => {
    show(channelSetting("stable"), undefined, report("stable", "0.9.95rc1", true, "0.9.95rc1"));
    expect(
      await screen.findByText(
        "You have release candidate 0.9.95rc1. It stays until Stable is as new; nothing is downgraded.",
      ),
    ).toBeVisible();
  });

  it("asks before Edge: Cancel saves nothing, the confirmation saves edge and says when it counts", async () => {
    const user = userEvent.setup();
    const { saves } = show(channelSetting("stable"));
    await user.click(screen.getByRole("radio", { name: "Edge" }));
    const ask = screen.getByRole("alertdialog", { name: "Switch to Edge?" });
    expect(
      within(ask).getByText(
        "On Edge, Heinzelmännchen installs new release candidates by itself once they have passed their acceptance tests and are old enough, at most one an hour. The desktop app does not update by itself on Edge: you update it in the Updates pane.",
      ),
    ).toBeVisible();
    expect(within(ask).getByText("Nothing installs now.")).toBeVisible();
    // On Stable the row itself does not carry the Edge warning; the question does.
    expect(screen.getAllByText(EDGE_UPDATES)).toHaveLength(1);
    // The lines just above the question are not said again inside it.
    expect(within(ask).queryByText(/Edge also takes/)).not.toBeInTheDocument();
    expect(within(ask).queryByText(/^Edge today/)).not.toBeInTheDocument();
    await user.click(within(ask).getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
    expect(saves()).toEqual([]);
    await user.click(screen.getByRole("radio", { name: "Edge" }));
    await user.click(screen.getByRole("button", { name: "Switch to Edge" }));
    expect(await screen.findByText("Saved. The next update check uses Edge.")).toBeVisible();
    expect(saves()).toEqual([{ key: "hz.update_channel", value: "edge", scope: "user" }]);
  });

  it("goes back to Stable without a question", async () => {
    const user = userEvent.setup();
    const { saves } = show(channelSetting("edge", "user"));
    // Someone already on Edge sees, in plain words, what updates by itself there and what does not.
    expect(screen.getByText(EDGE_UPDATES)).toBeVisible();
    await user.click(screen.getByRole("radio", { name: "Stable" }));
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
    await waitFor(() => expect(saves()).toEqual([{ key: "hz.update_channel", value: "stable", scope: "user" }]));
  });

  it("says a failed save plainly and keeps the channel", async () => {
    const user = userEvent.setup();
    show(channelSetting("stable"), () => ({ status: 500, body: { error: "The file could not be written." } }));
    await user.click(screen.getByRole("radio", { name: "Edge" }));
    await user.click(screen.getByRole("button", { name: "Switch to Edge" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Couldn't save the update channel: The file could not be written. Nothing changed.",
    );
    expect(screen.getByRole("radio", { name: "Stable" })).toHaveAttribute("aria-checked", "true");
    expect(screen.queryByText(/^Saved\./)).not.toBeInTheDocument();
  });

  it("can't be changed here when the environment sets it", async () => {
    const user = userEvent.setup();
    const { saves } = show(channelSetting("stable", "env"));
    expect(screen.getByText("Set by HZ_UPDATE_CHANNEL on this computer; change it there.")).toBeVisible();
    expect(screen.getByRole("radio", { name: "Edge" })).toBeDisabled();
    await user.click(screen.getByRole("radio", { name: "Edge" }));
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
    expect(saves()).toEqual([]);
  });
});

describe("PaneChannel", () => {
  it("names the channel in plain words, what Edge takes, and links to the choice in Settings", async () => {
    sessionStorage.setItem("hz.token", "test-token");
    mockApi({ "/api/system/channel": report("edge", "0.9.95rc1", true) });
    render(
      <Providers client={queryClient()}>
        <MemoryRouter initialEntries={["/chat"]}>
          <PaneChannel channel="edge" />
          <Where />
        </MemoryRouter>
      </Providers>,
    );
    expect(screen.getByText("Channel: Edge")).toBeVisible();
    expect(await screen.findByText("Edge today: release candidate 0.9.95rc1.")).toBeVisible();
    const change = screen.getByRole("button", { name: "Change update channel" });
    expect(change).toHaveTextContent("Change");
    await userEvent.setup().click(change);
    expect(await screen.findByTestId("where")).toHaveTextContent("/chat?settings=updates");
  });

  it("on Stable with a release candidate installed, says it stays", async () => {
    sessionStorage.setItem("hz.token", "test-token");
    mockApi({ "/api/system/channel": report("stable", "0.9.95rc1", true, "0.9.95rc1") });
    render(
      <Providers client={queryClient()}>
        <MemoryRouter>
          <PaneChannel channel="stable" />
        </MemoryRouter>
      </Providers>,
    );
    expect(screen.getByText("Channel: Stable")).toBeVisible();
    expect(
      await screen.findByText(
        "You have release candidate 0.9.95rc1. It stays until Stable is as new; nothing is downgraded.",
      ),
    ).toBeVisible();
  });

  it("asks nothing while the channel is unknown", () => {
    const api = mockApi({});
    const { container } = render(
      <Providers client={queryClient()}>
        <MemoryRouter>
          <PaneChannel channel={null} />
        </MemoryRouter>
      </Providers>,
    );
    expect(container).toBeEmptyDOMElement();
    expect(api.calls).toEqual([]);
  });
});
