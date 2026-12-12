import { type QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import { act, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "@/api/client";
import { READ_DEADLINE_MS } from "@/api/deadline";
import { queryClient } from "@/app/providers";
import { TopBar } from "@/layout/TopBar";

/** `AbortSignal.timeout` the test fires itself: what a minute without an answer does. */
function deadlines() {
  const fired: AbortController[] = [];
  vi.spyOn(AbortSignal, "timeout").mockImplementation((ms) => {
    expect(ms).toBe(READ_DEADLINE_MS);
    const late = new AbortController();
    fired.push(late);
    return late.signal;
  });
  return () => {
    for (const late of fired) late.abort(new DOMException("late", "TimeoutError"));
  };
}

/** A server that accepted the connection and never answers. */
const silent = (input: RequestInfo | URL, init?: RequestInit) =>
  new Promise<Response>((_, reject) => {
    const signal = init?.signal ?? (input as Request).signal;
    signal.addEventListener("abort", () => reject(signal.reason));
  });

function Read() {
  useQuery({ queryKey: ["system", "info"], queryFn: () => api.GET("/system/info"), retry: false });
  return null;
}

describe("a read the server never answers", () => {
  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it("stops the spinning, and the tooltip says what was read and what failed", async () => {
    const elapse = deadlines();
    vi.stubGlobal("fetch", vi.fn(silent));
    const client: QueryClient = queryClient();
    render(
      <QueryClientProvider client={client}>
        <MemoryRouter>
          <Read />
          <TopBar
            chatOpen={false}
            onToggleChat={() => {}}
            terminalOpen={false}
            onToggleTerminal={() => {}}
            calendarOpen={false}
            onOpenCalendar={() => {}}
          />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    const reload = screen.getByRole("button", { name: "Refresh" });
    await waitFor(() => expect(reload.getAttribute("title")).toMatch(/^Getting the latest data… .*system info/));
    expect(reload).toHaveAttribute("aria-busy", "true");
    await waitFor(() => {
      act(elapse);
      expect(reload).toHaveAttribute("aria-busy", "false");
    });
    expect(reload.getAttribute("title")).toMatch(/^Refresh failed: .*\(no answer within a minute\)$/);
  });
});
