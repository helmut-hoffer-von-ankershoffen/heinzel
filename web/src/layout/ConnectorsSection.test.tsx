import { fireEvent, render as mount, screen, waitFor } from "@testing-library/react";
import type { ReactElement } from "react";
import { MemoryRouter } from "react-router";
import { describe, expect, it, vi } from "vitest";
import { ConnectorsSection } from "./ConnectorsSection";

vi.mock("@/api/queries", () => ({
  useCapabilities: () => ({ data: { capabilities: [], adapters: [] } }),
  useConnectorReport: () => ({ data: undefined, isPending: false }),
  usePluginsPending: () => ({ data: [] }),
}));
vi.mock("./PluginsPending", () => ({ PluginsPending: () => null }));
vi.mock("@/plugins/Views", () => ({
  ViewSlot: ({ section }: { section: string }) => <p>Installed diagnostic for {section}</p>,
}));

// The sign-in rows read the location, so the section renders inside a router as it does in Settings.
const render = (ui: ReactElement) => mount(<MemoryRouter>{ui}</MemoryRouter>);

const props = { open: undefined, settings: [], onOpen: vi.fn(), renderSettings: () => null };

describe("Connectors while the installed plugins load", () => {
  it("says it is looking, never that none is installed", () => {
    render(<ConnectorsSection connectors={[]} loading {...props} />);
    expect(screen.getByRole("status")).toHaveTextContent("Looking for installed connectors…");
    expect(screen.queryByText(/No connector installed yet/)).not.toBeInTheDocument();
  });

  it("says none is installed once the plugins are known", () => {
    render(<ConnectorsSection connectors={[]} {...props} />);
    expect(screen.getByText(/No connector installed yet/)).toBeInTheDocument();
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
