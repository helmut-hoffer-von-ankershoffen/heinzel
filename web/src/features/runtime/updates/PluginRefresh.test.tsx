import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it } from "vitest";
import { mockApi } from "@/test/render";
import { PluginRefresh } from "./PluginRefresh";

const base = { distribution: "heinzel-acme", source: "git", restart_required: false, reason: null, fix: null };

function show() {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { mutations: { retry: false } } })}>
      <PluginRefresh name="heinzel-acme" />
    </QueryClientProvider>,
  );
}

it("checks first, then updates only when the person clicks Update", async () => {
  const { calls } = mockApi({
    "/api/system/plugin/refresh": (request: Request) =>
      new URL(request.url).searchParams.get("preview") === "true"
        ? { ...base, state: "ready", message: "ready" }
        : { ...base, state: "updated", message: "Updated heinzel-acme from its git. Restart hz to load it." },
  });
  const user = userEvent.setup();
  show();
  const button = await screen.findByRole("button", { name: "Update heinzel-acme" });
  expect(calls.map((call) => new URL(call.url).searchParams.get("preview"))).toEqual(["true"]);
  await user.click(button);
  expect(await screen.findByRole("status")).toHaveTextContent("Updated heinzel-acme");
  await waitFor(() =>
    expect(calls.some((call) => new URL(call.url).searchParams.get("preview") === "false")).toBe(true),
  );
});

it("shows why a plugin can't be updated and the fix, without a button", async () => {
  mockApi({
    "/api/system/plugin/refresh": {
      ...base,
      state: "blocked",
      message: "x",
      reason: "The checkout /work/acme has uncommitted changes.",
      fix: "Commit or stash them: git -C /work/acme status",
    },
  });
  show();
  expect(await screen.findByText("The checkout /work/acme has uncommitted changes.")).toBeInTheDocument();
  expect(screen.getByText(/Commit or stash them/)).toBeInTheDocument();
  expect(screen.queryByRole("button")).not.toBeInTheDocument();
});

it("says so when the update fails", async () => {
  let preview = true;
  mockApi({
    "/api/system/plugin/refresh": () => {
      if (preview) {
        preview = false;
        return { ...base, state: "ready", message: "ready" };
      }
      return new Response(JSON.stringify({ error: "Fetching origin failed. Check the network." }), { status: 400 });
    },
  });
  const user = userEvent.setup();
  show();
  await user.click(await screen.findByRole("button", { name: "Update heinzel-acme" }));
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "Couldn't update heinzel-acme: Fetching origin failed. Check the network.",
  );
});

it("says a failed look quietly, with the reason, and looks again on request", async () => {
  let down = true;
  mockApi({
    "/api/system/plugin/refresh": () =>
      down
        ? new Response(JSON.stringify({ error: "GitHub's request limit is used up." }), { status: 400 })
        : { ...base, state: "ready", message: "ready" },
  });
  const user = userEvent.setup();
  show();
  expect(await screen.findByText("Couldn't look for a newer heinzel-acme.")).toBeInTheDocument();
  expect(screen.getByText("GitHub's request limit is used up.")).toBeInTheDocument();
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  expect(screen.queryByText(/Couldn't update/)).not.toBeInTheDocument();
  down = false;
  await user.click(screen.getByRole("button", { name: "Look again for heinzel-acme" }));
  expect(await screen.findByRole("button", { name: "Update heinzel-acme" })).toBeInTheDocument();
  expect(screen.queryByText("Couldn't look for a newer heinzel-acme.")).not.toBeInTheDocument();
});
