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

it.each(["iOS", "iPadOS"])("explains how to use device AutoFill in the %s browser", (clientOS) => {
  const browser = vi.fn();
  Object.defineProperty(window, "heinzelDesktop", {
    value: { browser, clientFlavor: "native", clientOS },
    configurable: true,
  });
  render(<BrowserSettings />);
  const instructions = screen.getByText(/Settings → General → AutoFill & Passwords/);
  expect(instructions).not.toBeVisible();
  fireEvent.click(screen.getByText("Signing in to websites"));
  expect(instructions).toBeVisible();
  expect(instructions).toHaveTextContent("Enable Chrome for Google Password Manager.");
  expect(screen.getByText(/go back to the original website/)).toHaveTextContent(/in your default browser/);
  expect(browser).not.toHaveBeenCalled();
});

it("shows the native Mac clear scope and default browser fallback", () => {
  Object.defineProperty(window, "heinzelDesktop", {
    value: { browser: vi.fn(), clientFlavor: "native", clientOS: "macOS" },
    configurable: true,
  });
  render(<BrowserSettings />);
  const scope = screen.getByText(/Closes the built-in browser’s tabs on this device/);
  expect(scope).toHaveTextContent(/clears its site data.*signs you out of websites.*Bookmarks are kept/);
  expect(screen.queryByText(/forgets shared devices/)).toBeNull();
  fireEvent.click(screen.getByText("Signing in to websites"));
  expect(screen.getByText(/go back to the original website/)).toBeVisible();
  expect(screen.queryByText(/AutoFill & Passwords/)).toBeNull();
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
  expect(screen.queryByText("Signing in to websites")).toBeNull();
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
