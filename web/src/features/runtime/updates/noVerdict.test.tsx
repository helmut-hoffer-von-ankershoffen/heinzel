// While nobody can say whether a newer release passed its tests, the pane says so (ADR 0209).
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";
import { readUpdatePlan } from "@/features/runtime/updates/controller";
import { shell } from "@/test/fixtures";
import { mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";

vi.mock("@/features/runtime/updates/controller", async (load) => ({
  ...(await load<typeof import("@/features/runtime/updates/controller")>()),
  readUpdatePlan: vi.fn(),
}));

const setting = (key: string, value: unknown) => ({
  section: "hz",
  key,
  value,
  default: value,
  source: "default",
  env: `HZ_${key.toUpperCase()}`,
  description: "",
  json_schema: { type: typeof value, title: key, default: value, "x-live": true },
});
const now = new Date().toISOString();
const SAID = "hz couldn't ask whether 0.9.99rc76 passed its tests";

beforeEach(() => {
  mockApi({
    ...shell,
    // What was known an hour ago at most: nothing newer.
    "/api/update-status": {
      current: "0.9.99rc74",
      latest: "0.9.99rc74",
      installed_at: now,
      available: false,
      supported: true,
      reason: null,
      checked_at: now,
      last_ok_at: now,
      check_failed: false,
    },
    "/api/system/config/show": {
      files: [],
      settings: [setting("auto_update", true), setting("update_channel", "dev")],
      plugins: [],
    },
    "/api/auto-update": {
      enabled: true,
      reason: null,
      phase: "idle",
      version: "0.9.99rc74",
      core: null,
      plugins: {},
      message: null,
      core_held: null,
      core_checked: true,
      plugins_checked: true,
      checked_at: now,
    },
  });
  vi.mocked(readUpdatePlan).mockResolvedValue({
    current: "0.9.99rc74",
    latest: null,
    target: null,
    core: `hz 0.9.99rc74 stays: ${SAID}.`,
    left_out: null,
    desktop: false,
    desktop_running: false,
    daemon: false,
    plugins: [],
    token: "no-verdict",
  });
});

it("says in the pane why nothing newer is offered when the tests could not be asked", async () => {
  const user = userEvent.setup();
  renderAt("/");
  await user.click(await screen.findByRole("button", { name: /up to date/i }));
  const pane = await screen.findByRole("region", { name: /up to date|0\.9\.99rc74/i });
  await vi.waitFor(() => expect(readUpdatePlan).toHaveBeenCalled());
  await user.click(await within(pane).findByText("Review update details"));
  await within(pane).findByText(/newest release unknown|couldn't ask whether/);
  expect(pane).toHaveTextContent(SAID);
});
