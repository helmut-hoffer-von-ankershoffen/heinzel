import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, useLocation } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { SchemaSettingInfo } from "@/api/client";
import { Providers, queryClient } from "@/app/providers";
import {
  channelsToday,
  offeredChannels,
  saveFailed,
  staysLine,
  useChannelReport,
} from "@/features/runtime/updates/channel";
import { PaneChannel } from "@/features/runtime/updates/PaneChannel";
import { expectAccessible, mockApi } from "@/test/render";
import { Row } from "./SettingControls";
import { PAGES, settingPage } from "./settingsSections";

afterEach(() => vi.unstubAllGlobals());

const DEV_UPDATES =
  "On Dev, Heinzelmännchen installs each new build by itself once its checks passed, often several a day.";
const BETA_UPDATES = "On Beta, Heinzelmännchen installs each accepted candidate by itself, about one a day.";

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
      enum: ["stable", "beta", "dev", "main"],
      title: "Update channel",
      "x-live": true,
    },
  }) as unknown as SchemaSettingInfo;

const report = (channel: string, dev: string | null, candidate: boolean, installed = "0.9.92") => ({
  channel,
  changed: false,
  statement: "",
  dev,
  dev_candidate: candidate,
  beta: "0.9.94",
  installed,
  installed_candidate: installed.includes("rc"),
  installed_ahead: installed.includes("rc"),
});

function show(
  setting: SchemaSettingInfo,
  set: (request: Request) => unknown = () => "/config.toml",
  channel: ReturnType<typeof report> & { left_out?: string } = report("stable", "0.9.94", false),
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

function Today() {
  return <p>{channelsToday(useChannelReport("dev").data).join(" ")}</p>;
}

it("asks again at the next look when Beta couldn't be asked, not after five minutes", async () => {
  let beta: string | null = null;
  mockApi({ "/api/system/channel": () => ({ ...report("dev", "0.9.95", false), beta }) });
  const client = new QueryClient();
  const look = () =>
    render(
      <QueryClientProvider client={client}>
        <Today />
      </QueryClientProvider>,
    );
  const first = look();
  expect(await screen.findByText("Beta today: couldn't check right now. Dev today: 0.9.95.")).toBeInTheDocument();
  first.unmount();
  beta = "0.9.94";
  look();
  expect(await screen.findByText("Beta today: 0.9.94. Dev today: 0.9.95.")).toBeInTheDocument();
});

describe("channel words", () => {
  it("offers Stable, Beta and Dev, Main only to someone already on it, and only what the schema allows", () => {
    expect(offeredChannels("stable", ["stable", "beta", "dev", "main"])).toEqual(["stable", "beta", "dev"]);
    expect(offeredChannels("main", ["stable", "beta", "dev", "main"])).toEqual(["stable", "beta", "dev", "main"]);
    expect(offeredChannels("stable", ["stable"])).toEqual(["stable"]);
    expect(offeredChannels("bogus")).toEqual(["stable", "beta", "dev"]);
  });

  it("says what Beta and Dev take today, a build as people read it", () => {
    expect(channelsToday(undefined)).toEqual([]);
    expect(channelsToday({ beta: "0.9.100", dev: "0.9.101.dev3" })).toEqual([
      "Beta today: 0.9.100.",
      "Dev today: 0.9.101-dev.3.",
    ]);
    expect(channelsToday({ beta: null, dev: "0.9.99rc27" })).toEqual([
      "Beta today: couldn't check right now.",
      "Dev today: 0.9.99rc27.",
    ]);
  });

  it("says why nothing is on Beta, from what the channels take now, and what it gets until then", () => {
    const empty = (dev: string | null) => channelsToday({ beta: "0.9.98", dev, beta_is_stable: true })[0];
    expect(empty("0.9.99rc75")).toBe(
      "Beta today: Stable's 0.9.98 until it gets its own, because the test versions of 0.9.99 go to Dev only.",
    );
    expect(empty("0.9.99")).toBe(
      "Beta today: Stable's 0.9.98 until it gets its own, because 0.9.99 has not passed all tests for Beta yet.",
    );
    // Dev at Stable's version, at a build, or not known now: no reason is claimed that the channels don't give.
    for (const dev of ["0.9.98", "0.9.99.dev3", null])
      expect(empty(dev)).toBe(
        "Beta today: Stable's 0.9.98 until it gets its own, because no next version is ready to try.",
      );
  });

  it("says a failed save in one plain sentence that nothing changed", () => {
    expect(saveFailed(new Error("disk full"))).toBe("Couldn't save the update channel: disk full. Nothing changed.");
    expect(saveFailed(new Error("Disk full."))).toBe("Couldn't save the update channel: Disk full. Nothing changed.");
  });

  it("says that a version newer than the channel stays and nothing is downgraded", () => {
    const ahead = { installed: "0.9.101.dev3", installed_ahead: true };
    expect(staysLine("stable", ahead)).toBe(
      "You stay on 0.9.101-dev.3 until Stable is newer. Then it updates by itself; nothing is downgraded.",
    );
    expect(staysLine("beta", ahead)).toBe(
      "You stay on 0.9.101-dev.3 until Beta is newer. Then it updates by itself; nothing is downgraded.",
    );
    expect(staysLine("main", ahead)).toBeNull();
    expect(staysLine("stable", { installed: "0.9.94", installed_ahead: false })).toBeNull();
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
    expect(within(group).getByRole("radio", { name: "Dev" })).toHaveAttribute("aria-checked", "false");
    expect(within(group).queryByRole("radio", { name: "Main branch" })).not.toBeInTheDocument();
    expect(
      screen.getByText("Dev: every new build as soon as it passed a few tests. You can switch back any time."),
    ).toBeVisible();
    expect(await screen.findByText("Dev today: 0.9.94.")).toBeVisible();
    expect(screen.getByText(/Going back to Stable never downgrades/)).toBeVisible();
    expect(saves()).toEqual([]);
    await expectAccessible(container);
  });

  it.each([["bogus"], [null]])("shows Stable for a saved value it does not know (%s)", (value) => {
    show(channelSetting(value));
    expect(screen.getByRole("radio", { name: "Stable" })).toHaveAttribute("aria-checked", "true");
    expect(screen.getByRole("radio", { name: "Dev" })).toHaveAttribute("aria-checked", "false");
  });

  it("on Stable with a release candidate installed, says it stays", async () => {
    show(channelSetting("stable"), undefined, report("stable", "0.9.95rc1", true, "0.9.95rc1"));
    expect(
      await screen.findByText(
        "You stay on 0.9.95rc1 until Stable is newer. Then it updates by itself; nothing is downgraded.",
      ),
    ).toBeVisible();
  });

  it("asks before Dev: Cancel saves nothing, the confirmation saves dev and says when it counts", async () => {
    const user = userEvent.setup();
    const { saves } = show(channelSetting("stable"));
    await user.click(screen.getByRole("radio", { name: "Dev" }));
    const ask = screen.getByRole("alertdialog", { name: "Switch to Dev?" });
    expect(within(ask).getByText(DEV_UPDATES)).toBeVisible();
    expect(within(ask).getByText("Nothing installs now.")).toBeVisible();
    // On Stable the row itself does not carry the Dev warning; the question does.
    expect(screen.getAllByText(DEV_UPDATES)).toHaveLength(1);
    // The lines just above the question are not said again inside it.
    expect(within(ask).queryByText(/^Dev: every/)).not.toBeInTheDocument();
    expect(within(ask).queryByText(/^Dev today/)).not.toBeInTheDocument();
    await user.click(within(ask).getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
    expect(saves()).toEqual([]);
    await user.click(screen.getByRole("radio", { name: "Dev" }));
    await user.click(screen.getByRole("button", { name: "Switch to Dev" }));
    expect(await screen.findByText("Saved. The next update check uses Dev.")).toBeVisible();
    expect(saves()).toEqual([{ key: "hz.update_channel", value: "dev", scope: "user" }]);
  });

  it("asks before Beta too, with Beta's own words", async () => {
    const user = userEvent.setup();
    const { saves } = show(channelSetting("stable"));
    await user.click(screen.getByRole("radio", { name: "Beta" }));
    const ask = screen.getByRole("alertdialog", { name: "Switch to Beta?" });
    expect(within(ask).getByText(BETA_UPDATES)).toBeVisible();
    await user.click(within(ask).getByRole("button", { name: "Switch to Beta" }));
    expect(await screen.findByText("Saved. The next update check uses Beta.")).toBeVisible();
    expect(saves()).toEqual([{ key: "hz.update_channel", value: "beta", scope: "user" }]);
  });

  it("goes back to Stable without a question", async () => {
    const user = userEvent.setup();
    const { saves } = show(channelSetting("dev", "user"));
    // Someone already on Dev sees, in plain words, what updates by itself there and what does not.
    expect(screen.getByText(DEV_UPDATES)).toBeVisible();
    await user.click(screen.getByRole("radio", { name: "Stable" }));
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
    await waitFor(() => expect(saves()).toEqual([{ key: "hz.update_channel", value: "stable", scope: "user" }]));
  });

  it("says a failed save plainly and keeps the channel", async () => {
    const user = userEvent.setup();
    show(channelSetting("stable"), () => ({ status: 500, body: { error: "The file could not be written." } }));
    await user.click(screen.getByRole("radio", { name: "Dev" }));
    await user.click(screen.getByRole("button", { name: "Switch to Dev" }));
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
    expect(screen.getByRole("radio", { name: "Dev" })).toBeDisabled();
    await user.click(screen.getByRole("radio", { name: "Dev" }));
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
    expect(saves()).toEqual([]);
  });
});

const FAILED = "0.9.99rc75 did not pass its tests, so it is left out.";

describe("what a channel left out", () => {
  it("stands in Settings under what Dev takes today, each sentence on its own line", async () => {
    const mine = "hz 0.9.99rc74, which you have, did not pass its tests; the next one that passes replaces it.";
    show(channelSetting("dev", "user"), undefined, {
      ...report("dev", "0.9.99rc73", true, "0.9.99rc74"),
      left_out: `${FAILED}\n${mine}`,
    });
    expect(await screen.findByText("Dev today: 0.9.99rc73.")).toBeVisible();
    expect(screen.getByText(FAILED)).toBeVisible();
    expect(screen.getByText(mine)).toBeVisible();
  });

  it.each([
    [undefined, true],
    [null, false],
  ])("follows in the pane the plan under the button once there is one (%s)", async (leftOut, shown) => {
    sessionStorage.setItem("hz.token", "test-token");
    mockApi({ "/api/system/channel": { ...report("dev", "0.9.99rc74", true), left_out: FAILED } });
    render(
      <Providers client={queryClient()}>
        <MemoryRouter>
          <PaneChannel channel="dev" leftOut={leftOut} />
        </MemoryRouter>
      </Providers>,
    );
    expect(await screen.findByText("Dev today: 0.9.99rc74.")).toBeVisible();
    expect(screen.queryByText(FAILED) !== null).toBe(shown);
  });
});

describe("PaneChannel", () => {
  it("names the channel in plain words, what Dev takes, and links to the choice in Settings", async () => {
    sessionStorage.setItem("hz.token", "test-token");
    mockApi({ "/api/system/channel": report("dev", "0.9.95rc1", true) });
    render(
      <Providers client={queryClient()}>
        <MemoryRouter initialEntries={["/chat"]}>
          <PaneChannel channel="dev" />
          <Where />
        </MemoryRouter>
      </Providers>,
    );
    expect(screen.getByText("Channel: Dev")).toBeVisible();
    expect(await screen.findByText("Dev today: 0.9.95rc1.")).toBeVisible();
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
        "You stay on 0.9.95rc1 until Stable is newer. Then it updates by itself; nothing is downgraded.",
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
