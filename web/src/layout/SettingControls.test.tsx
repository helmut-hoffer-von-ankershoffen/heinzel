import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { SchemaSettingInfo } from "@/api/client";
import { pendingSettings } from "./pendingSettings";
import { SchemaValue } from "./SchemaValue";
import { Row as SettingRow } from "./SettingControls";
import { SettingsRestartBar } from "./SettingsRestartBar";
import { controlFor, unwrap } from "./settingSchema";

const mutate = vi.fn();
const batch = vi.fn();
const lookUp = vi.fn();
const capabilities = vi.hoisted(() => ({ pending: false }));
vi.mock("@/api/queries", () => ({
  useSetSetting: () => ({ mutate, mutateAsync: vi.fn(), isPending: false }),
  useSetSettings: () => ({ mutateAsync: batch, error: null }),
  useLookUpTown: () => ({ mutate: lookUp, isPending: false }),
  usePlaces: () => ({ data: undefined }),
  usePluginsPending: () => ({ data: undefined }),
  useCapabilities: () => ({
    data: capabilities.pending
      ? undefined
      : {
          capabilities: [
            { name: "calendar", bound: null, how: "unbound" },
            { name: "mail", bound: "oak", how: "automatic" },
            { name: "tracker", bound: "core-tracker", how: "default" },
            { name: "meetings", bound: "a-very-long-meetings-adapter-name", how: "automatic" },
            { name: "documents", bound: "drive", adapters: ["drive", "wiki"], multiple: true, how: "configured" },
          ],
          adapters: [
            { adapter: "maple", capability: "calendar", distribution: "sample-maple", module: "maple" },
            { adapter: "brave-search", capability: "web-search", distribution: "heinzel-brave", module: "brave" },
            { adapter: "oak", capability: "mail", distribution: "sample-oak", module: "oak" },
            {
              adapter: "drive",
              capability: "documents",
              distribution: "sample-drive",
              module: "drive",
              links: ["drive.example.test"],
            },
            {
              adapter: "wiki",
              capability: "documents",
              distribution: "sample-wiki",
              module: "wiki",
              links: ["wiki.example.test"],
            },
            {
              adapter: "plain",
              capability: "documents",
              distribution: "sample-plain",
              module: "plain",
              links: ["drive.example.test"],
            },
          ],
        },
  }),
  useConfig: () => ({ data: { can_reveal: false, settings: [] } }),
  useInfo: () => ({ data: { modules: [{ qualname: "maple", summary: "Sample calendar" }] } }),
}));
vi.mock("@/features/runtime/lifecycle/RestartAndApply", () => ({
  RestartAndApply: ({
    changes,
    settings,
    preserve,
    onUnsupported,
    onApplied,
    deferredMessage,
    cancel,
  }: {
    changes: string[];
    settings?: { section: string; key: string; value: unknown }[];
    preserve: (signal: AbortSignal) => Promise<void>;
    onUnsupported: () => Promise<void>;
    onApplied?: () => void;
    deferredMessage: string;
    cancel?: { label: string; onClick: () => void };
  }) => (
    <>
      <output data-testid="expected-settings">{JSON.stringify(settings ?? [])}</output>
      <output data-testid="deferred-message">{deferredMessage}</output>
      <button
        type="button"
        onClick={async () => {
          await preserve(new AbortController().signal);
          onApplied?.();
        }}
      >
        Restart now: {changes.join(", ")}
      </button>
      <button type="button" onClick={() => void onUnsupported().catch(() => undefined)}>
        Unsupported restart
      </button>
      {cancel && (
        <button type="button" onClick={cancel.onClick}>
          {cancel.label}
        </button>
      )}
    </>
  ),
}));

beforeEach(() => {
  mutate.mockClear();
  batch.mockReset().mockResolvedValue({});
  pendingSettings.reset();
});

/** A row as Settings shows it: with the dialog's one bar for changes that wait for a restart. */
function Row({ setting }: { setting: SchemaSettingInfo }) {
  return (
    <>
      <SettingRow setting={setting} />
      <SettingsRestartBar />
    </>
  );
}

const setting = (source: string): SchemaSettingInfo => ({
  section: "sample",
  key: "limit",
  description: "Limit",
  env: "HZ_SAMPLE__LIMIT",
  source,
  value: 8,
  default: 3,
  json_schema: { type: "number" },
});

const enabled = (value: boolean): SchemaSettingInfo => ({
  ...setting("user"),
  key: "enabled",
  value,
  default: false,
  json_schema: { type: "boolean" },
});

describe("Schema setting metadata", () => {
  it("preserves outer nullable annotations without replacing branch constraints", () => {
    const schema = unwrap({
      anyOf: [{ type: "string", minItems: 1 }, { type: "null" }],
      format: "iana-timezone",
      default: null,
    });
    expect(schema).toMatchObject({ type: "string", format: "iana-timezone", minItems: 1, default: null });
    expect(controlFor(schema)).toEqual({ kind: "timezone" });
  });

  it("uses declared friendly labels while saving the enum value", async () => {
    const onChange = vi.fn();
    render(
      <SchemaValue
        label="Channel"
        schema={{
          type: "string",
          enum: ["release", "main"],
          "x-labels": { release: "Releases", main: "Newest commit" },
        }}
        value="release"
        disabled={false}
        onChange={onChange}
      />,
    );
    await userEvent
      .setup()
      .selectOptions(
        screen.getByRole("combobox", { name: "Channel" }),
        screen.getByRole("option", { name: "Newest commit" }),
      );
    expect(onChange).toHaveBeenCalledWith("main");
  });

  it("formats hours from schema metadata even with a translated label", () => {
    render(
      <SchemaValue
        label="Arbeitszeit"
        schema={{ type: "integer", minimum: 0, maximum: 24, "x-unit": "hour-of-day" }}
        value={9}
        disabled={false}
        onChange={vi.fn()}
      />,
    );
    expect(screen.getByRole("option", { name: "09:00" })).toHaveValue("9");
  });

  it("does not infer clock times from an English field name", () => {
    render(
      <SchemaValue
        label="Hours retained"
        schema={{ type: "integer", minimum: 1, maximum: 24 }}
        value={9}
        disabled={false}
        onChange={vi.fn()}
      />,
    );
    expect(screen.getByRole("option", { name: "9" })).toHaveValue("9");
  });

  it("does not offer a user-scope reset for a project value", () => {
    render(<Row setting={setting("project")} />);
    expect(screen.queryByRole("button", { name: "Reset" })).not.toBeInTheDocument();
  });

  it("does not remove a user override until the shared restart-and-apply confirmation", async () => {
    render(<Row setting={setting("user")} />);
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "Reset" }));
    expect(batch).not.toHaveBeenCalled();
    await user.click(screen.getByRole("button", { name: /Restart now: Limit/ }));
    expect(batch).toHaveBeenCalledExactlyOnceWith({ assign: [], unset: ["sample.limit"] });
  });

  it("stages a fixed four from automatic capacity and resets it to automatic", async () => {
    const automatic = {
      ...setting("default"),
      section: "system.daemon",
      key: "max_children",
      default: null,
      value: null,
      json_schema: {
        title: "Parallel tasks",
        anyOf: [{ type: "integer", minimum: 1, maximum: 64 }, { type: "null" }],
      },
    };
    const { rerender } = render(<Row setting={automatic} />);
    const user = userEvent.setup();
    const number = screen.getByRole("spinbutton", { name: "Parallel tasks" });
    expect(number).toHaveValue(null);
    await user.type(number, "4");
    await user.tab();
    expect(screen.getByTestId("expected-settings")).toHaveTextContent('"value":4');
    await user.click(screen.getByRole("button", { name: /Restart now: Parallel tasks/ }));
    expect(batch).toHaveBeenLastCalledWith({ assign: ["system.daemon.max_children=4"], unset: [] });

    rerender(<Row setting={{ ...automatic, value: 4, source: "user" }} />);
    expect(number).toHaveValue(4);
    await user.click(screen.getByRole("button", { name: "Reset" }));
    expect(screen.getByTestId("expected-settings")).toHaveTextContent('"value":null');
    await user.click(screen.getByRole("button", { name: /Restart now: Parallel tasks/ }));
    expect(batch).toHaveBeenLastCalledWith({ assign: [], unset: ["system.daemon.max_children"] });
  });

  it("stages an ordinary switch value until the shared confirmation is pressed", async () => {
    render(
      <Row
        setting={{
          ...setting("user"),
          key: "enabled",
          value: true,
          default: false,
          json_schema: { type: "boolean" },
        }}
      />,
    );
    const user = userEvent.setup();
    await user.click(screen.getByRole("switch", { name: "Enabled" }));
    expect(batch).not.toHaveBeenCalled();
    await user.click(screen.getByRole("button", { name: /Restart now: Enabled/ }));
    expect(batch).toHaveBeenCalledExactlyOnceWith({ assign: ["sample.enabled=false"], unset: [] });
  });

  it("shows a staged adapter choice as chosen until it is applied or cancelled", async () => {
    render(
      <Row
        setting={{
          ...setting("default"),
          section: "capabilities",
          key: "calendar",
          description: "Calendar",
          value: null,
          default: null,
          json_schema: {
            type: "string",
            title: "Calendar",
            "x-options": { source: "adapters", capability: "calendar", none: "none" },
          },
        }}
      />,
    );
    const user = userEvent.setup();
    const choice = screen.getByRole("combobox", { name: "Calendar" });
    await user.selectOptions(choice, "maple");
    expect(choice).toHaveValue("maple");
    expect(batch).not.toHaveBeenCalled();
    await user.click(screen.getByRole("button", { name: "Discard" }));
    expect(screen.getByRole("combobox", { name: "Calendar" })).toHaveValue("");
  });

  it("looks a town up once it is saved, and not while somebody types or when the save fails", async () => {
    mutate.mockReset();
    const place = {
      ...setting("user"),
      section: "system.place",
      key: "workspace",
      value: "",
      default: "",
      json_schema: { type: "string", "x-live": true },
    };
    render(<SettingRow setting={place} />);
    await userEvent.type(screen.getByRole("textbox"), "Vilar Velho");
    expect(mutate).not.toHaveBeenCalled();
    await userEvent.keyboard("{Enter}");
    expect(mutate).toHaveBeenCalledOnce();
    const [saved, then] = mutate.mock.calls[0] as [object, { onSuccess: () => void }];
    expect(saved).toEqual({ key: "system.place.workspace", value: "Vilar Velho" });
    expect(lookUp).not.toHaveBeenCalled(); // it isn't saved yet
    then.onSuccess();
    expect(lookUp).toHaveBeenCalledOnce();
  });

  it("drops a staged change and says so when the value changed elsewhere meanwhile", async () => {
    const { rerender } = render(<Row setting={enabled(true)} />);
    const user = userEvent.setup();
    await user.click(screen.getByRole("switch", { name: "Enabled" }));
    expect(screen.getByRole("button", { name: /Restart now: Enabled/ })).toBeInTheDocument();
    rerender(<Row setting={enabled(false)} />);
    expect(screen.queryByRole("button", { name: /Restart now: Enabled/ })).not.toBeInTheDocument();
    const notice = screen.getByText(/Changed elsewhere/);
    expect(notice).toHaveAttribute("role", "status");
    expect(notice.textContent?.length).toBeLessThanOrEqual(60);
    expect(batch).not.toHaveBeenCalled();
    await user.click(screen.getByRole("switch", { name: "Enabled" }));
    expect(screen.queryByText(/Changed elsewhere/)).not.toBeInTheDocument();
  });

  it.each(["Unsupported restart", "Restart now: Enabled"])(
    "never flags its own save as changed elsewhere, even when the refetch lands first (%s)",
    async (button) => {
      const { rerender } = render(<Row setting={enabled(true)} />);
      batch.mockImplementation(async () => {
        rerender(<Row setting={enabled(false)} />);
        await new Promise((resolve) => setTimeout(resolve, 0));
        return {};
      });
      const user = userEvent.setup();
      await user.click(screen.getByRole("switch", { name: "Enabled" }));
      await user.click(screen.getByRole("button", { name: button }));
      await new Promise((resolve) => setTimeout(resolve, 10));
      expect(screen.queryByText(/Changed elsewhere/)).not.toBeInTheDocument();
    },
  );

  it("watches for a change elsewhere again when its own save failed", async () => {
    const { rerender } = render(<Row setting={enabled(true)} />);
    batch.mockRejectedValue(new Error("refused"));
    const user = userEvent.setup();
    await user.click(screen.getByRole("switch", { name: "Enabled" }));
    await user.click(screen.getByRole("button", { name: "Unsupported restart" }));
    await new Promise((resolve) => setTimeout(resolve, 0));
    rerender(<Row setting={enabled(false)} />);
    expect(screen.getByText(/Changed elsewhere/)).toBeInTheDocument();
  });

  it("keeps a change it saved itself staged until applied, not flagged as changed elsewhere", async () => {
    const { rerender } = render(<Row setting={enabled(true)} />);
    const user = userEvent.setup();
    await user.click(screen.getByRole("switch", { name: "Enabled" }));
    await user.click(screen.getByRole("button", { name: "Unsupported restart" }));
    rerender(<Row setting={enabled(false)} />);
    expect(screen.queryByText(/Changed elsewhere/)).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Restart now: Enabled/ })).toBeInTheDocument();
  });

  it("saves only after the shared unsupported confirmation", async () => {
    render(
      <Row
        setting={{ ...setting("user"), key: "enabled", value: true, default: false, json_schema: { type: "boolean" } }}
      />,
    );
    const user = userEvent.setup();
    await user.click(screen.getByRole("switch", { name: "Enabled" }));
    expect(screen.getByTestId("deferred-message")).toHaveTextContent("Saved. It applies the next time Heinzel starts.");
    expect(batch).not.toHaveBeenCalled();
    await user.click(screen.getByRole("button", { name: "Unsupported restart" }));
    expect(batch).toHaveBeenCalledExactlyOnceWith({ assign: ["sample.enabled=false"], unset: [] });
  });

  it("never populates a secret editor with a masked report value", () => {
    render(
      <Row
        setting={{
          ...setting("user"),
          key: "token",
          value: "**********",
          default: null,
          json_schema: { anyOf: [{ type: "string", format: "password", writeOnly: true }, { type: "null" }] },
        }}
      />,
    );
    expect(screen.queryByDisplayValue("**********")).not.toBeInTheDocument();
    expect(screen.getByLabelText("Token")).toHaveAttribute("type", "password");
  });
});

describe("Declared installed choices", () => {
  it("names a service as people do, never by its adapter and package", () => {
    render(
      <SchemaValue
        label="Web search"
        schema={{ type: "string", "x-options": { source: "adapters", capability: "web-search", none: "none" } }}
        value="brave-search"
        disabled={false}
        onChange={vi.fn()}
      />,
    );
    expect(screen.getByRole("option", { name: "Brave Search" })).toHaveValue("brave-search");
  });

  it("filters capability adapters and saves explicit None as the declared sentinel", async () => {
    const onChange = vi.fn();
    render(
      <SchemaValue
        label="Provider"
        schema={{ type: "string", "x-options": { source: "adapters", capability: "calendar", none: "none" } }}
        value="maple"
        disabled={false}
        onChange={onChange}
      />,
    );
    expect(screen.getByRole("option", { name: "Sample Maple" })).toBeInTheDocument();
    expect(screen.queryByRole("option", { name: /oak/i })).not.toBeInTheDocument();
    await userEvent.setup().selectOptions(screen.getByRole("combobox", { name: "Provider" }), "none");
    expect(onChange).toHaveBeenCalledWith("none");
  });

  it("shows an unavailable selected adapter without silently replacing it", () => {
    render(
      <SchemaValue
        label="Provider"
        schema={{ type: "string", "x-options": { source: "adapters", capability: "calendar" } }}
        value="missing"
        disabled={false}
        onChange={vi.fn()}
      />,
    );
    expect(screen.getByRole("combobox", { name: "Provider" })).toHaveValue("missing");
    expect(screen.getByRole("option", { name: /missing.*unavailable/i })).toBeInTheDocument();
  });

  it("says which adapter serves an unset capability, and not set when none does", () => {
    const { unmount } = render(
      <SchemaValue
        label="Mail"
        schema={{ type: "string", "x-options": { source: "adapters", capability: "mail", none: "none" } }}
        value={null}
        disabled={false}
        onChange={vi.fn()}
      />,
    );
    expect(screen.getByRole("option", { name: "not set: Sample Oak serves it until you choose" })).toBeInTheDocument();
    unmount();
    render(
      <SchemaValue
        label="Calendar"
        schema={{ type: "string", "x-options": { source: "adapters", capability: "calendar", none: "none" } }}
        value={null}
        disabled={false}
        onChange={vi.fn()}
      />,
    );
    expect(screen.getByRole("option", { name: "not set" })).toBeInTheDocument();
  });

  it("says who serves it only when hz chose it automatically, not for a core default", () => {
    render(
      <SchemaValue
        label="Tracker"
        schema={{ type: "string", "x-options": { source: "adapters", capability: "tracker", none: "none" } }}
        value={null}
        disabled={false}
        onChange={vi.fn()}
      />,
    );
    expect(screen.getByRole("option", { name: "not set" })).toBeInTheDocument();
    expect(screen.queryByText(/until you choose/)).not.toBeInTheDocument();
  });

  it("cuts a long adapter name short within the pane and shows it whole as a tooltip", () => {
    render(
      <SchemaValue
        label="Meetings"
        schema={{ type: "string", "x-options": { source: "adapters", capability: "meetings", none: "none" } }}
        value={null}
        disabled={false}
        onChange={vi.fn()}
      />,
    );
    const shown = "not set: a-very-long-meet… serves it until you choose";
    expect(screen.getByRole("option", { name: shown })).toBeInTheDocument();
    expect(shown.length).toBeLessThanOrEqual(60);
    expect(screen.getByRole("combobox", { name: "Meetings" })).toHaveAttribute(
      "title",
      "not set: a-very-long-meetings-adapter-name serves it until you choose",
    );
  });

  const documents = {
    anyOf: [{ type: "string" }, { type: "array", items: { type: "string" } }, { type: "null" }],
    title: "Documents",
    "x-options": { source: "adapters", capability: "documents", none: "none", multiple: true },
  };

  it("switches several documents connectors on at once and keeps the first as the default", async () => {
    const onChange = vi.fn();
    const { rerender } = render(
      <SchemaValue label="Documents" schema={documents} value="drive" disabled={false} onChange={onChange} />,
    );
    const group = screen.getByRole("group", { name: "Documents" });
    expect(group).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: "Sample Drive" })).toBeChecked();
    expect(screen.getByRole("checkbox", { name: "Sample Wiki" })).not.toBeChecked();
    // A list of switches offers no "None": switching every one off is none.
    expect(screen.queryByRole("checkbox", { name: "None" })).not.toBeInTheDocument();
    await userEvent.setup().click(screen.getByRole("checkbox", { name: "Sample Wiki" }));
    expect(onChange).toHaveBeenCalledWith(["drive", "wiki"]);
    rerender(
      <SchemaValue
        label="Documents"
        schema={documents}
        value={["drive", "wiki"]}
        disabled={false}
        onChange={onChange}
      />,
    );
    expect(screen.getByRole("checkbox", { name: "Sample Wiki" })).toBeChecked();
    expect(screen.getByText(/Sample Drive, the first, is the default/)).toBeInTheDocument();
    await userEvent.setup().click(screen.getByRole("checkbox", { name: "Sample Drive" }));
    expect(onChange).toHaveBeenLastCalledWith(["wiki"]);
  });

  it("warns when connectors that are on open links on the same host, as doctor does", () => {
    const { rerender } = render(
      <SchemaValue
        label="Documents"
        schema={documents}
        value={["drive", "wiki"]}
        disabled={false}
        onChange={vi.fn()}
      />,
    );
    expect(screen.queryByText(/Links refused/)).not.toBeInTheDocument();
    rerender(
      <SchemaValue
        label="Documents"
        schema={documents}
        value={["drive", "plain"]}
        disabled={false}
        onChange={vi.fn()}
      />,
    );
    const warning = screen.getByText("Links refused: two connectors claim the same host");
    expect(warning.textContent?.length).toBeLessThanOrEqual(60);
    expect(screen.getByText("drive.example.test: Sample Drive, Sample Plain")).toBeVisible();
    expect(warning).not.toHaveAttribute("title");
  });

  it("reads a saved none as every documents connector off", () => {
    render(<SchemaValue label="Documents" schema={documents} value="none" disabled={false} onChange={vi.fn()} />);
    expect(screen.getByRole("checkbox", { name: "Sample Drive" })).not.toBeChecked();
    expect(screen.getByRole("checkbox", { name: "Sample Wiki" })).not.toBeChecked();
    expect(screen.queryByText(/is the default/)).not.toBeInTheDocument();
  });

  it("chooses the multiple control from the declared options, not only from an array type", () => {
    expect(controlFor(documents)).toMatchObject({ kind: "installed", multiple: true });
    expect(controlFor({ type: "string", "x-options": { source: "adapters", capability: "calendar" } })).toMatchObject({
      kind: "installed",
      multiple: false,
    });
  });

  it("shows and saves each documents connector once, even from a list that names one twice", async () => {
    const onChange = vi.fn();
    capabilities.pending = true;
    try {
      const { unmount } = render(
        <SchemaValue
          label="Documents"
          schema={documents}
          value={["drive", "drive"]}
          disabled={false}
          onChange={onChange}
        />,
      );
      expect(screen.getAllByRole("checkbox", { name: /drive/ })).toHaveLength(1);
      unmount();
    } finally {
      capabilities.pending = false;
    }
    render(
      <SchemaValue
        label="Documents"
        schema={documents}
        value={["drive", "drive"]}
        disabled={false}
        onChange={onChange}
      />,
    );
    await userEvent.setup().click(screen.getByRole("checkbox", { name: "Sample Wiki" }));
    expect(onChange).toHaveBeenLastCalledWith(["drive", "wiki"]);
  });

  it("never calls a saved adapter unavailable while the choices are still loading", () => {
    capabilities.pending = true;
    try {
      render(
        <SchemaValue
          label="Provider"
          schema={{ type: "string", "x-options": { source: "adapters", capability: "calendar" } }}
          value="maple"
          disabled={false}
          onChange={vi.fn()}
        />,
      );
      expect(screen.getByRole("combobox", { name: "Provider" })).toHaveValue("maple");
      expect(screen.getByRole("option", { name: "maple" })).toBeInTheDocument();
      expect(screen.queryByRole("option", { name: /unavailable/i })).not.toBeInTheDocument();
    } finally {
      capabilities.pending = false;
    }
  });

  it("selects modules from the runtime inventory while preserving unavailable selections", async () => {
    const onChange = vi.fn();
    render(
      <SchemaValue
        label="Disabled modules"
        schema={{ type: "array", items: { type: "string" }, "x-options": { source: "modules" } }}
        value={["missing"]}
        disabled={false}
        onChange={onChange}
      />,
    );
    expect(screen.getByRole("checkbox", { name: /missing.*unavailable/i })).toBeChecked();
    await userEvent.setup().click(screen.getByRole("checkbox", { name: /maple/ }));
    expect(onChange).toHaveBeenCalledWith(["missing", "maple"]);
  });
});

describe("Safe generic setting edits", () => {
  it("does not submit a masked secret on focus, blur or Enter without a replacement", async () => {
    render(
      <Row
        setting={{
          ...setting("user"),
          key: "token",
          value: "**********",
          json_schema: { type: "string", format: "password" },
        }}
      />,
    );
    const user = userEvent.setup();
    await user.click(screen.getByLabelText("Token"));
    await user.keyboard("{Enter}{Tab}");
    expect(mutate).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
  });

  it("stages a replacement secret and writes it only after restart-and-apply confirmation", async () => {
    render(
      <Row
        setting={{
          ...setting("user"),
          key: "token",
          value: "**********",
          json_schema: { type: "string", writeOnly: true },
        }}
      />,
    );
    const user = userEvent.setup();
    await user.type(screen.getByLabelText("Token"), "example-replacement");
    await user.tab();
    expect(batch).not.toHaveBeenCalled();
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(batch).not.toHaveBeenCalled();
    await user.click(screen.getByRole("button", { name: /Restart now: Token/ }));
    expect(batch).toHaveBeenCalledExactlyOnceWith({ assign: ['sample.token="example-replacement"'], unset: [] });
    expect(screen.getByLabelText("Token")).toHaveValue("");
  });

  it("never includes a staged secret in the loaded-settings verification expectation", async () => {
    render(
      <Row
        setting={{
          ...setting("user"),
          key: "token",
          value: null,
          default: null,
          json_schema: { anyOf: [{ type: "string", format: "password", writeOnly: true }, { type: "null" }] },
        }}
      />,
    );
    const user = userEvent.setup();
    await user.type(screen.getByLabelText("Token"), "new-secret-value");
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(screen.getByTestId("expected-settings")).toHaveTextContent("[]");
    expect(screen.getByTestId("expected-settings")).not.toHaveTextContent("new-secret-value");
  });

  it("keeps environment-owned values read-only with no Reset", () => {
    render(<Row setting={setting("env")} />);
    expect(screen.getByLabelText("Limit")).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Reset" })).not.toBeInTheDocument();
  });

  it("follows a value that changed elsewhere, and leaves what somebody is typing", async () => {
    const limit = (value: number): SchemaSettingInfo => ({
      ...setting("user"),
      section: "heinzel",
      key: "message_max_usd",
      value,
      default: 1,
      json_schema: { title: "Most per message", type: "number", "x-live": true },
    });
    const shown = render(<SettingRow setting={limit(1)} />);
    const field = screen.getByLabelText("Most per message");
    shown.rerender(<SettingRow setting={limit(2)} />);
    expect(field).toHaveValue(2);
    await userEvent.type(field, "5");
    shown.rerender(<SettingRow setting={limit(3)} />);
    expect(field).toHaveValue(25);
    await userEvent.type(field, "{Enter}");
    shown.rerender(<SettingRow setting={limit(25)} />);
    shown.rerender(<SettingRow setting={limit(4)} />);
    expect(field).toHaveValue(4);
  });

  it("shows the declared numeric unit beside its editor", () => {
    render(<Row setting={{ ...setting("default"), json_schema: { type: "number", "x-unit": "days" } }} />);
    expect(screen.getByText("days")).toBeInTheDocument();
  });

  it("preserves a branch default when the nullable wrapper does not declare one", () => {
    expect(
      unwrap({ anyOf: [{ type: "integer", minimum: 1, default: 2 }, { type: "null" }], type: "object", minimum: -1 }),
    ).toMatchObject({ type: "integer", minimum: 1, default: 2 });
  });
});

describe("Declared duration and path formats", () => {
  it("edits the canonical duration amount and unit without converting it", async () => {
    const onChange = vi.fn();
    render(
      <SchemaValue
        label="Offline after"
        schema={{ type: "string", format: "duration" }}
        value="36h"
        disabled={false}
        onChange={onChange}
      />,
    );
    const user = userEvent.setup();
    expect(screen.getByRole("textbox", { name: "Offline after amount" })).toHaveValue("36");
    await user.selectOptions(screen.getByRole("combobox", { name: "Offline after unit" }), "m");
    expect(onChange).toHaveBeenCalledWith("36m");
  });

  it("does not save a fractional or zero duration amount", async () => {
    const onChange = vi.fn();
    render(
      <SchemaValue
        label="Interval"
        schema={{ type: "string", format: "duration" }}
        value="2d"
        disabled={false}
        onChange={onChange}
      />,
    );
    const user = userEvent.setup();
    const amount = screen.getByRole("textbox", { name: "Interval amount" });
    await user.clear(amount);
    await user.type(amount, "0");
    await user.tab();
    expect(onChange).not.toHaveBeenCalled();
    expect(screen.getByRole("alert")).toHaveTextContent("positive whole number");
  });

  it("edits path arrays as individual entries", async () => {
    const onChange = vi.fn();
    render(
      <SchemaValue
        label="Folders"
        schema={{ type: "array", items: { type: "string", format: "path" } }}
        value={["/tmp/sample"]}
        disabled={false}
        onChange={onChange}
      />,
    );
    await userEvent.setup().type(screen.getByRole("textbox", { name: "Add to Folders" }), "/tmp/other{Enter}");
    expect(onChange).toHaveBeenCalledWith(["/tmp/sample", "/tmp/other"]);
  });
});

it("stages registered preview switches and preserves unknown configured values", async () => {
  const user = userEvent.setup();
  render(
    <Row
      setting={{
        ...setting("user"),
        section: "hz",
        key: "features",
        value: ["old_flag"],
        json_schema: {
          type: "array",
          title: "Preview features",
          "x-feature-catalog": { connected_history: "Private history preview" },
        },
      }}
    />,
  );
  expect(screen.queryByRole("switch", { name: "Old flag" })).not.toBeInTheDocument();
  await user.click(screen.getByRole("switch", { name: "Connected history" }));
  expect(screen.getByTestId("expected-settings")).toHaveTextContent('"value":["old_flag","connected_history"]');
  await user.click(screen.getByRole("button", { name: "Restart now: Preview features" }));
  expect(batch).toHaveBeenCalledWith({ assign: ['hz.features=["old_flag", "connected_history"]'], unset: [] });
});

it("disables preview switches overridden by the environment", () => {
  render(
    <Row
      setting={{
        ...setting("env"),
        section: "hz",
        key: "features",
        value: [],
        json_schema: {
          type: "array",
          "x-feature-catalog": { connected_history: "Private history preview" },
        },
      }}
    />,
  );
  expect(screen.getByRole("switch", { name: "Connected history" })).toBeDisabled();
});

it.each(["project", "explicit", "env"])(
  "prevents applying staged preview flags after a %s override",
  async (source) => {
    const user = userEvent.setup();
    const features = {
      ...setting("user"),
      section: "hz",
      key: "features",
      value: [],
      json_schema: {
        type: "array",
        title: "Preview features",
        "x-feature-catalog": { connected_history: "Private history preview" },
      },
    };
    const { rerender } = render(<Row setting={features} />);
    await user.click(screen.getByRole("switch", { name: "Connected history" }));
    expect(screen.getByRole("button", { name: "Restart now: Preview features" })).toBeVisible();

    rerender(<Row setting={{ ...features, source }} />);
    expect(screen.getByRole("switch", { name: "Connected history" })).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Restart now: Preview features" })).not.toBeInTheDocument();
    expect(screen.getByText(/Changed elsewhere/)).toHaveAttribute("role", "status");
    expect(screen.queryByRole("button", { name: "Discard" })).not.toBeInTheDocument();
    expect(batch).not.toHaveBeenCalled();
  },
);

describe("Declared values with free entry and nested objects (z348)", () => {
  const tracker = {
    type: "string",
    "x-options": {
      source: "values",
      values: ["none", "beads", "acme-tracker"],
      labels: { none: "Off", beads: "Beads (local)" },
      free: true,
    },
  };
  const beads = {
    type: "object",
    properties: {
      path: { type: "string", format: "path", title: "Path" },
      prefix: { type: "string", title: "Prefix" },
      sync: { type: "boolean", title: "Sync" },
    },
  };

  it("reads a values source as a choice with free entry, and a nested model as an object of controls", () => {
    expect(controlFor(tracker)).toEqual({
      kind: "values",
      values: ["none", "beads", "acme-tracker"],
      labels: { none: "Off", beads: "Beads (local)" },
      free: true,
    });
    expect(controlFor(beads)).toMatchObject({
      kind: "object",
      properties: [["path"], ["prefix"], ["sync"]].map(([k]) => [k, expect.anything()]),
    });
    // A dict of objects stays JSON text under Advanced.
    expect(controlFor({ type: "object", additionalProperties: beads })).toEqual({ kind: "text" });
    expect(controlFor({ type: "object", properties: {} })).toEqual({ kind: "text" });
  });

  it("chooses a listed value by its label, and Other… opens a field for any name", async () => {
    const onChange = vi.fn();
    const user = userEvent.setup();
    const { rerender } = render(
      <SchemaValue label="Tracker" schema={tracker} value="none" disabled={false} onChange={onChange} />,
    );
    const select = screen.getByRole("combobox", { name: "Tracker" });
    expect(screen.getByRole("option", { name: "Off" })).toBeInTheDocument();
    expect(screen.getByRole("option", { name: "acme-tracker" })).toBeInTheDocument();
    await user.selectOptions(select, screen.getByRole("option", { name: "Beads (local)" }));
    expect(onChange).toHaveBeenLastCalledWith("beads");
    await user.selectOptions(select, screen.getByRole("option", { name: "Other…" }));
    const other = screen.getByRole("textbox", { name: "Tracker: other" });
    await user.type(other, "my-tracker{Enter}");
    expect(onChange).toHaveBeenLastCalledWith("my-tracker");
    rerender(<SchemaValue label="Tracker" schema={tracker} value="my-tracker" disabled={false} onChange={onChange} />);
    expect(screen.getByRole("combobox", { name: "Tracker" })).toHaveValue("\u0000other");
    expect(screen.getByRole("textbox", { name: "Tracker: other" })).toHaveValue("my-tracker");
  });

  it("offers no Other… when the values are closed", () => {
    render(
      <SchemaValue
        label="Tracker"
        schema={{ ...tracker, "x-options": { ...tracker["x-options"], free: false } }}
        value="none"
        disabled={false}
        onChange={vi.fn()}
      />,
    );
    expect(screen.queryByRole("option", { name: "Other…" })).not.toBeInTheDocument();
  });

  it("edits one property of a nested model and hands back the whole object", async () => {
    const onChange = vi.fn();
    const user = userEvent.setup();
    render(
      <SchemaValue
        label="Beads"
        schema={beads}
        value={{ path: "/tmp/a", prefix: "hz", sync: false }}
        disabled={false}
        onChange={onChange}
      />,
    );
    const group = screen.getByRole("group", { name: "Beads" });
    expect(group).toBeInTheDocument();
    const path = screen.getByRole("textbox", { name: "Path" });
    await user.clear(path);
    await user.type(path, "/tmp/b{Enter}");
    expect(onChange).toHaveBeenLastCalledWith({ path: "/tmp/b", prefix: "hz", sync: false });
    await user.click(screen.getByRole("checkbox", { name: "Sync" }));
    expect(onChange).toHaveBeenLastCalledWith({ path: "/tmp/a", prefix: "hz", sync: true });
  });

  it("saves an edited issues.beads.path as one inline table of the whole object", async () => {
    render(
      <Row
        setting={{
          section: "issues",
          key: "beads",
          description: "Beads",
          env: "HZ_ISSUES__BEADS",
          source: "default",
          value: { path: "/tmp/a", prefix: "hz", sync: false },
          default: { path: "/tmp/a", prefix: "hz", sync: false },
          json_schema: { ...beads, "x-live": true },
        }}
      />,
    );
    const user = userEvent.setup();
    const path = screen.getByRole("textbox", { name: "Path" });
    await user.clear(path);
    await user.type(path, "/tmp/b{Enter}");
    expect(mutate).toHaveBeenLastCalledWith({
      key: "issues.beads",
      value: '{ path = "/tmp/b", prefix = "hz", sync = false }',
    });
  });
});
