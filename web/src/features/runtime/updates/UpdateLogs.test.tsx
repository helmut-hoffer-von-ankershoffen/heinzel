import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { assertActionStructure } from "@/components/PaneActions";
import { UpdateLogs } from "@/features/runtime/updates/UpdateLogs";

afterEach(() => vi.unstubAllGlobals());

function mount() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <UpdateLogs />
    </QueryClientProvider>,
  );
}

it("Logs opens a dialog with the newest lines of the update log, and Close closes it", async () => {
  const fetch = vi.fn(async () => new Response("2026-11-28T10:00:00+00:00 WARNING update.auto.failed reason=uv\n"));
  vi.stubGlobal("fetch", fetch);
  mount();
  fireEvent.click(screen.getByRole("button", { name: "Logs" }));
  const dialog = screen.getByRole("dialog", { name: "Update log" });
  expect(await within(dialog).findByText(/update\.auto\.failed reason=uv/)).toBeInTheDocument();
  const request = (fetch.mock.calls[0] as unknown as [Request])[0];
  expect(new URL(request.url).pathname).toBe("/api/auto-update/log");
  expect(() => assertActionStructure(dialog)).not.toThrow();
  fireEvent.click(within(dialog).getByRole("button", { name: "Close" }));
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
});

it("says so when the log is empty or can't be read", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => new Response("")),
  );
  mount();
  fireEvent.click(screen.getByRole("button", { name: "Logs" }));
  expect(await screen.findByText("Nothing logged yet.")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Close" }));
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => new Response("{}", { status: 409 })),
  );
  fireEvent.click(screen.getByRole("button", { name: "Logs" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("The update log can't be read.");
});
