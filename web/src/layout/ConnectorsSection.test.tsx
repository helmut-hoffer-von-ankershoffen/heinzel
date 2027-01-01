import { fireEvent, render as mount, screen, waitFor } from "@testing-library/react";
import type { ReactElement } from "react";
import { MemoryRouter } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ConnectorsSection } from "./ConnectorsSection";

const host = vi.hoisted(() => ({ local: true, report: undefined as unknown }));
vi.mock("@/lib/browser", async (original) => ({ ...(await original<object>()), isLocalServer: () => host.local }));
vi.mock("@/api/queries", () => ({
  useCapabilities: () => ({ data: { capabilities: [], adapters: [] } }),
  useConnectorReport: () => ({ data: host.report, isPending: false }),
  usePluginsPending: () => ({ data: [] }),
}));
vi.mock("./McpConnectors", () => ({ McpConnectors: () => <p>The MCP servers</p> }));
vi.mock("./PluginsPending", () => ({ PluginsPending: () => null }));
vi.mock("./ConnectorSignIn", () => ({
  ConnectorSignIn: ({ title }: { title: string }) => <p>Sign in to {title} here</p>,
}));
vi.mock("./ConnectorAccounts", () => ({ ConnectorAccounts: () => null }));
vi.mock("@/plugins/Views", () => ({
  ViewSlot: ({ section, setup }: { section: string; setup: boolean }) =>
    setup ? <p>Set up {section}</p> : <p>Installed diagnostic for {section}</p>,
}));

// The sign-in rows read the location, so the section renders inside a router as it does in Settings.
const render = (ui: ReactElement) => mount(<MemoryRouter>{ui}</MemoryRouter>);

const props = { open: undefined, settings: [], onOpen: vi.fn(), renderSettings: () => null };

describe("Connectors while the installed plugins load", () => {
  it("says it is looking, never that none is installed", () => {
    render(<ConnectorsSection connectors={[]} loading {...props} />);
    expect(screen.getByRole("status")).toHaveTextContent("Looking for installed connectors…");
    expect(screen.queryByText(/No connector plugins installed/)).not.toBeInTheDocument();
  });

  it("says none is installed once the plugins are known", () => {
    render(<ConnectorsSection connectors={[]} {...props} />);
    expect(screen.getByText(/No connector plugins installed/)).toBeInTheDocument();
  });
});

it("opens only the selected connector's installed diagnostics when requested", async () => {
  const connector = {
    id: "google",
    title: "Google",
    groups: ["google"],
    plugin: {
      name: "google",
      distribution: "heinzel-google",
      summary: "Connects documents",
      modules: ["google", "google"],
      enabled: true,
      first_party: true,
      capabilities: ["google:documents"],
      version: "1.0.0",
    },
  };
  render(<ConnectorsSection connectors={[connector]} {...props} open={connector} />);
  expect(screen.getAllByText("Set up google")).toHaveLength(1);
  expect(screen.queryByText("Installed diagnostic for google")).not.toBeInTheDocument();
  fireEvent.click(screen.getByText("Diagnostics"));
  await waitFor(() => expect(screen.getAllByText("Installed diagnostic for google")).toHaveLength(1));
  fireEvent.click(screen.getByText("Diagnostics"));
  await waitFor(() => expect(screen.queryByText("Installed diagnostic for google")).not.toBeInTheDocument());
});

it("shows a long connector name whole on its card, wrapped instead of cut (yfgg)", () => {
  const title = "Atlassian Jira, Confluence and Bitbucket Cloud for the whole team";
  const connector = {
    id: "atlassian",
    title,
    groups: ["atlassian"],
    plugin: {
      name: "atlassian",
      distribution: "heinzel-atlassian",
      summary: "Connects tracker and documents",
      modules: ["atlassian"],
      enabled: true,
      first_party: true,
      capabilities: ["atlassian:tracker"],
      version: "1.0.0",
    },
  };
  render(<ConnectorsSection connectors={[connector]} {...props} />);
  const name = screen.getByText(title);
  // A phone has no hover to read a cut name: the card wraps it, even a single long word.
  expect(name).not.toHaveClass("truncate");
  expect(name).toHaveClass("[overflow-wrap:anywhere]");
});

describe("a sign-in Heinzel can't run itself (61x27)", () => {
  const connector = {
    id: "atlassian",
    title: "Atlassian",
    groups: ["atlassian"],
    plugin: {
      name: "atlassian",
      distribution: "heinzel-atlassian",
      summary: "Connects a tracker",
      modules: ["atlassian"],
      enabled: true,
      first_party: true,
      capabilities: ["atlassian:tracker"],
      version: "1.0.0",
    },
  };
  const command = "acli jira auth login";

  function show(local: boolean, signed_in: boolean | null, more = {}) {
    host.local = local;
    host.report = {
      connectors: [
        {
          name: "atlassian",
          title: "Atlassian",
          distribution: "heinzel-atlassian",
          login: { signed_in, account: null },
          sign_in: false,
          connect: [command],
          checks: [],
          ...more,
        },
      ],
    };
    render(<ConnectorsSection connectors={[connector]} {...props} open={connector} />);
  }

  afterEach(() => {
    host.local = true;
    host.report = undefined;
  });

  it.each([false, null])("gives this computer the command to run, with signed_in %s", (signed_in) => {
    show(true, signed_in);
    const details = screen.getByText("How to sign in to Atlassian").closest("details");
    expect(details).not.toHaveAttribute("open");
    expect(screen.getByText(command).closest("details")).toBe(details);
    expect(screen.getByRole("button", { name: `Run in terminal: ${command}` })).toBeInTheDocument();
  });

  it("tells another device where to run it and offers no way to run it", () => {
    show(false, false);
    expect(screen.getByText(/Run this on the computer running Heinzel/)).toBeInTheDocument();
    expect(screen.getByText(command)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: new RegExp(command) })).not.toBeInTheDocument();
  });

  it("says nothing to run once signed in", () => {
    show(true, true);
    expect(screen.queryByText(command)).not.toBeInTheDocument();
  });

  it.each([true, false])("speaks of a setup, not a sign-in, where the tool has none (local %s)", (local) => {
    show(local, null, { login: null, connect: ["hz setup atlassian"] });
    expect(screen.queryByText(/^Sign-in|sign in to/)).not.toBeInTheDocument();
    const details = screen.getByText("How to set up Atlassian").closest("details");
    expect(screen.getByText("hz setup atlassian").closest("details")).toBe(details);
    expect(screen.getByRole("heading", { name: "Setup" })).toBeInTheDocument();
    expect(screen.queryAllByRole("button", { name: "Run in terminal: hz setup atlassian" })).toHaveLength(
      local ? 1 : 0,
    );
  });

  it("shows neither where there is nothing to sign in to or to set up", () => {
    show(true, null, { login: null, connect: [] });
    expect(screen.queryByRole("heading", { name: /Setup|Sign-in/ })).not.toBeInTheDocument();
  });

  it("offers hz's own sign-in also before anything is known of it", () => {
    show(true, null, { login: null, sign_in: true });
    expect(screen.getByRole("heading", { name: "Sign-in" })).toBeInTheDocument();
    expect(screen.getByText("Sign in to Atlassian here")).toBeInTheDocument();
  });
});
