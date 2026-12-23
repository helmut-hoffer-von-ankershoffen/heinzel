import { act, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { dropSessionToken, notifyAuthorityChange } from "@/api/token";
import { mockApi } from "@/test/render";
import { App } from "../App";

afterEach(() => {
  localStorage.clear();
  sessionStorage.clear();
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
