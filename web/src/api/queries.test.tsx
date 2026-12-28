import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook } from "@testing-library/react";
import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";
import { keys } from "./keys";
import { useExpert, useSetSetting } from "./queries";

const wrap =
  (client: QueryClient) =>
  ({ children }: { children: ReactNode }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>;

describe("useExpert", () => {
  it("keeps a client's default of fetching nothing, as fixture pages set it", async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    const client = new QueryClient({ defaultOptions: { queries: { enabled: false, retry: false } } });
    renderHook(() => useExpert(), { wrapper: wrap(client) });
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(fetchMock).not.toHaveBeenCalled();
    vi.unstubAllGlobals();
  });

  it("reads only the cached mode when asked for cached only", async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    client.setQueryData(["system", "expert"], { expert: true });
    const { result } = renderHook(() => useExpert(true), { wrapper: wrap(client) });
    expect(result.current.data).toEqual({ expert: true });
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(fetchMock).not.toHaveBeenCalled();
    vi.unstubAllGlobals();
  });
});

describe("useSetSetting", () => {
  it.each([
    ["suggest.tracker", true],
    ["hz.point_at_it", true],
    ["org.name", false],
  ])("after a change of %s, what is known about suggestions is asked again: %s", async (key, again) => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(Response.json({})));
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const known = [keys.suggest.ready, keys.suggest.list];
    for (const each of known) client.setQueryData(each, {});
    const { result } = renderHook(() => useSetSetting(), { wrapper: wrap(client) });
    await act(() => result.current.mutateAsync({ key, value: "acme" }));
    expect(known.map((each) => client.getQueryState(each)?.isInvalidated)).toEqual([again, again]);
    vi.unstubAllGlobals();
  });
});
