// `sdk.startPointing()`: a page of a plugin may let the person point at something, as the footer's button does.
import { act, fireEvent, render, renderHook, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider, useLocation } from "react-router";
import { beforeEach, expect, it, vi } from "vitest";
import { onMenuAction } from "@/about/menu";
import { offerPointing, resetPoint } from "@/features/point/store";
import { useSearchParams } from "@/lib/address";
import { base } from "@/test/chat";
import { mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";
import { takePress, useGesture } from "./saveOnClick";
import { type ViewEntry, viewSDK } from "./Views";

const press = vi.hoisted(() => ({ genuine: true }));
vi.mock("./saveOnClick", async (original) => {
  const real = await original<typeof import("./saveOnClick")>();
  // jsdom can't make a trusted event; the real check has its own test below.
  return { ...real, takePress: vi.fn(() => press.genuine) };
});

const board: ViewEntry = {
  id: "acme:board",
  title: "Board",
  fallback: "Use the CLI.",
  slot: "page",
  order: 0,
  refresh: 60,
  abi: 1,
  section: null,
  route: "/plugins/acme",
  bundle: "/plugin-assets/acme/board/index.js",
  styles: [],
  actions: {},
  source: null,
  problem: null,
};
/** The page of a plugin with a button of its own beside its field. */
const Board = () => (
  <div>
    <p>What should be different?</p>
    {viewSDK.startPointing && (
      <button type="button" onClick={() => viewSDK.startPointing?.()}>
        Point at it
      </button>
    )}
  </div>
);
function openBoard(ready: boolean) {
  const { calls } = mockApi({
    ...base,
    "/api/system/ui/views": [board],
    "/api/suggest/ready": { ready, reason: ready ? null : "Switched off.", settings: null },
  });
  const { client } = renderAt("/plugins/acme");
  client.setQueryData(["view-factory", board.id, board.bundle], () => Board);
  return calls;
}
const picker = () => screen.findByRole("dialog", { name: "Pick what should be different" });

beforeEach(() => {
  resetPoint();
  press.genuine = true;
  document.elementsFromPoint = () => [];
});

it("is absent once it is switched off, so the page hides its button", async () => {
  const calls = openBoard(false);
  await screen.findByText("What should be different?");
  await waitFor(() => expect(calls.some((call) => call.url.endsWith("/api/suggest/ready"))).toBe(true));
  expect(viewSDK.startPointing).toBeUndefined();
  expect(screen.queryByRole("button", { name: "Point at it" })).toBeNull();
});

it("opens the picker on the person's click, and only then", async () => {
  openBoard(true);
  const button = await screen.findByRole("button", { name: "Point at it" });
  press.genuine = false; // the page calls it by itself
  await userEvent.click(button);
  expect(takePress).toHaveBeenCalled();
  expect(screen.queryByRole("dialog", { name: "Pick what should be different" })).toBeNull();
  press.genuine = true;
  await userEvent.click(button);
  await picker();
});

it("does nothing for a page that kept it from when it was offered", async () => {
  openBoard(true);
  await screen.findByRole("button", { name: "Point at it" });
  const kept = viewSDK.startPointing;
  expect(kept).toBeDefined();
  act(() => offerPointing(false)); // it was switched off
  expect(viewSDK.startPointing).toBeUndefined();
  const asked = vi.fn();
  const stop = onMenuAction(["suggest"], asked);
  act(() => kept?.());
  expect(asked).not.toHaveBeenCalled();
  act(() => offerPointing(true));
  act(() => kept?.());
  expect(asked).toHaveBeenCalledOnce();
  stop();
});

it("takes a trusted press in a view once, and nothing a page makes up", async () => {
  const real = (await vi.importActual<typeof import("./saveOnClick")>("./saveOnClick")).takePress;
  vi.stubGlobal("navigator", { ...navigator, userActivation: { isActive: true } });
  const target = document.createElement("button");
  const { result } = renderHook(() => useGesture());
  const click = (isTrusted: boolean) =>
    result.current.handlers.onClickCapture({ nativeEvent: { isTrusted }, target } as never);
  expect(real()).toBe(false);
  click(false);
  expect(real()).toBe(false);
  click(true);
  expect(real()).toBe(true);
  expect(real()).toBe(false);
  vi.unstubAllGlobals();
});

it("gives a view the app's own way to change the address, and the rest of the router as it is", () => {
  expect(viewSDK.router.useSearchParams).toBe(useSearchParams);
  expect(viewSDK.router.useLocation).toBe(useLocation);
});

function DefaultView() {
  const [params, setParams] = viewSDK.router.useSearchParams({ view: "today", tag: ["one", "two"] });
  return (
    <button
      type="button"
      onClick={() =>
        setParams((current) => {
          current.set("read", current.get("view") ?? "unset");
          current.delete("view");
          return current;
        })
      }
    >
      {params.get("view") ?? "unset"}
    </button>
  );
}

it("gives a plugin its defaults until the first write while keeping newer parameters", async () => {
  const router = createMemoryRouter([{ path: "/", element: <DefaultView /> }]);
  render(<RouterProvider router={router} />);
  const button = screen.getByRole("button", { name: "today" });
  expect(router.state.location.search).toBe("");
  await act(async () => {
    void router.navigate("/?inside=done");
    fireEvent.click(button);
  });
  expect(router.state.location.search).toBe("?inside=done&tag=one&tag=two&read=today");
  expect(button).toHaveTextContent("unset");
  await act(async () => fireEvent.click(button));
  expect(router.state.location.search).toBe("?inside=done&tag=one&tag=two&read=unset");
});
