import { QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render as mount, screen, waitFor } from "@testing-library/react";
import type { ReactElement } from "react";
import { afterEach, expect, it, vi } from "vitest";
import { queryClient } from "@/app/providers";
import { BrowserSettings } from "./BrowserSettings";

// The Chrome sign-ins block reads the API; these tests are about the desktop controls, so its reads stay unanswered.
const render = (element: ReactElement) =>
  mount(<QueryClientProvider client={queryClient()}>{element}</QueryClientProvider>);

afterEach(() => {
  Reflect.deleteProperty(window, "heinzelDesktop");
});

it("shows the scope and clears browsing data from Browser settings", async () => {
  const browser = vi.fn(async () => ({ notice: null }));
  Object.defineProperty(window, "heinzelDesktop", { value: { browser }, configurable: true });
  render(<BrowserSettings />);
  expect(screen.getByText(/Clears browsing history and site data/)).toHaveTextContent(/signs you out/);
  expect(screen.getByText(/Bookmarks are kept/)).toBeVisible();
  expect(screen.getByText(/Some websites forbid automated use of an account/)).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "Clear browsing data" }));
  await waitFor(() => expect(browser).toHaveBeenCalledWith({ action: "clear" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Browsing data cleared.");
});

it("reports a failed clear and allows retry", async () => {
  const browser = vi.fn().mockRejectedValueOnce(new Error("disk")).mockResolvedValue({ notice: null });
  Object.defineProperty(window, "heinzelDesktop", { value: { browser }, configurable: true });
  render(<BrowserSettings />);
  fireEvent.click(screen.getByRole("button", { name: "Clear browsing data" }));
  expect(await screen.findByRole("alert")).toHaveTextContent(/could not be cleared/);
  fireEvent.click(screen.getByRole("button", { name: "Clear browsing data" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Browsing data cleared.");
});

it("reports a native clear failure returned as a notice", async () => {
  const browser = vi.fn(async () => ({ notice: "clear-failed" }));
  Object.defineProperty(window, "heinzelDesktop", { value: { browser }, configurable: true });
  render(<BrowserSettings />);
  fireEvent.click(screen.getByRole("button", { name: "Clear browsing data" }));
  expect(await screen.findByRole("alert")).toHaveTextContent(/could not be cleared/);
  expect(screen.queryByRole("status")).toBeNull();
  expect(screen.queryByText(/built-in browser is part of the desktop app/)).toBeNull();
});

it("does not offer desktop browsing-data controls in a web browser", () => {
  render(<BrowserSettings />);
  expect(screen.queryByRole("button", { name: "Clear browsing data" })).toBeNull();
  expect(screen.getByText(/built-in browser is part of the desktop app/)).toBeVisible();
});

it("lets the person keep agents out of the Mac app's browser, and shows no switch elsewhere", async () => {
  let kept = true;
  const browserAgents = vi.fn(async (on?: boolean) => {
    kept = on ?? kept;
    return kept;
  });
  Object.defineProperty(window, "heinzelDesktop", { value: { browserAgents }, configurable: true });
  const { unmount } = render(<BrowserSettings />);
  const toggle = screen.getByRole("switch", { name: "Let Heinzels and other agents use this browser" });
  await waitFor(() => expect(toggle).toBeChecked());
  fireEvent.click(toggle);
  await waitFor(() => expect(toggle).not.toBeChecked());
  expect(browserAgents).toHaveBeenLastCalledWith(false);
  unmount();
  Reflect.deleteProperty(window, "heinzelDesktop");
  render(<BrowserSettings />);
  expect(screen.queryByRole("switch", { name: /agents use this browser/ })).toBeNull();
});
