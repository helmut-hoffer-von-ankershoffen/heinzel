import { act, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { dropSessionToken, notifyAuthorityChange } from "@/api/token";
import { mockApi } from "@/test/render";
import { App, askFirstScreen } from "../App";

afterEach(() => {
  localStorage.clear();
  sessionStorage.clear();
});

it("gives what it asked for early only to the sign-in that asked", async () => {
  Element.prototype.scrollIntoView ??= vi.fn();
  const asked: (string | null)[] = [];
  mockApi({
    "/api/org/meetings": (request: Request) => {
      asked.push(request.headers.get("Authorization"));
      return {};
    },
  });
  sessionStorage.setItem("hz.token", "first");
  askFirstScreen();
  render(<App hasToken />);
  await waitFor(() => expect(asked).toEqual(["Bearer first"]));
  act(() => dropSessionToken());
  act(() => {
    sessionStorage.setItem("hz.token", "second");
    notifyAuthorityChange();
  });
  await waitFor(() => expect(asked).toEqual(["Bearer first", "Bearer second"]));
});

it("asks anew when another sign-in took over before the app was drawn", async () => {
  Element.prototype.scrollIntoView ??= vi.fn();
  const { calls } = mockApi({ "/api/org/meetings": {} });
  sessionStorage.setItem("hz.token", "first");
  askFirstScreen();
  sessionStorage.setItem("hz.token", "second");
  render(<App hasToken />);
  const asked = () =>
    calls.filter(({ url }) => url.endsWith("/api/org/meetings")).map(({ headers }) => headers.get("Authorization"));
  await waitFor(() => expect(asked()).toEqual(["Bearer first", "Bearer second"]));
});

it("shows how to sign in, not a workspace full of errors, once this device was removed", async () => {
  Element.prototype.scrollIntoView ??= vi.fn();
  mockApi({});
  sessionStorage.setItem("hz.token", "session");
  localStorage.setItem("hz.device", "hzd_mine");
  render(<App hasToken />);
  act(() => dropSessionToken()); // the session goes first; the device token still counts
  expect(screen.queryByRole("heading", { name: /link/i })).toBeNull();
  act(() => {
    localStorage.removeItem("hz.device");
    notifyAuthorityChange();
  });
  expect(await screen.findByRole("heading", { level: 1 })).toBeInTheDocument();
  expect(document.querySelector('[data-testid="app-shell"]')).toBeNull();
});
