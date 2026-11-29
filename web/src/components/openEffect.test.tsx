import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderHook } from "@testing-library/react";
import type { ReactNode } from "react";
import { MemoryRouter } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import { useEffectRunner } from "./Contributions";

afterEach(() => {
  delete (window as Window & { heinzelDesktop?: unknown }).heinzelDesktop;
  vi.restoreAllMocks();
});

const wrapper = ({ children }: { children: ReactNode }) => (
  <QueryClientProvider client={new QueryClient()}>
    <MemoryRouter>{children}</MemoryRouter>
  </QueryClientProvider>
);

it("opens a contribution's OpenUrl link through openLink: the host's built-in browser first (syexk)", async () => {
  const browser = vi.fn(async () => ({ ok: true }));
  Object.assign(window, { heinzelDesktop: { browser } });
  const open = vi.spyOn(window, "open").mockReturnValue(null);
  const { result } = renderHook(() => useEffectRunner(), { wrapper });
  result.current.run({ kind: "open", url: "https://example.test/report" });
  await vi.waitFor(() =>
    expect(browser).toHaveBeenCalledWith({ action: "new-tab", url: "https://example.test/report" }),
  );
  expect(open).not.toHaveBeenCalled();
});

it("refuses a contribution link that is not http(s)", async () => {
  const open = vi.spyOn(window, "open").mockReturnValue(null);
  const { result } = renderHook(() => useEffectRunner(), { wrapper });
  result.current.run({ kind: "open", url: "javascript:alert(1)" });
  await new Promise((resolve) => setTimeout(resolve, 0));
  expect(open).not.toHaveBeenCalled();
});
