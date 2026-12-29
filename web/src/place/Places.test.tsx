import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { SchemaPlacesView } from "@/api/client";
import { switchedOff } from "./device";
import { PlacesPane } from "./Places";

const { change, tell, view } = vi.hoisted(() => ({
  change: vi.fn(),
  tell: vi.fn(),
  view: { data: undefined as unknown },
}));
vi.mock("@/api/queries", () => ({
  usePlaces: () => view,
  useChangePlaces: () => ({ mutate: change, mutateAsync: change, isPending: false, error: null }),
}));
vi.mock("./NamedPlaces", () => ({ NamedPlaces: () => null })); // it has its own tests
vi.mock("./where", () => ({ tellWhere: tell }));

const lisbon = {
  town: "Lisbon",
  near: false,
  region: "Lisbon",
  country: "Portugal",
  latitude: 38.72,
  longitude: -9.14,
};
const places = (more: object = {}) =>
  ({
    you: {
      note: "Lisbon, Portugal, measured just now on this browser.",
      place: { ...lisbon, at: "2026-12-28T12:00:00Z" },
    },
    workspace: { note: "Not known: nobody has said it.", place: null },
    together: false,
    tell_others: true,
    devices: [
      { id: "own", name: "this browser", this: true, know: true, jobs: false, used: "2026-12-28T12:00:00Z" },
      { id: "phone", name: "an iPhone", this: false, know: true, jobs: true, used: null },
    ],
    ...more,
  }) as unknown as SchemaPlacesView;

beforeEach(() => {
  view.data = places();
  change.mockResolvedValue(undefined);
  tell.mockResolvedValue("given");
});
afterEach(() => {
  vi.clearAllMocks();
  localStorage.clear();
});

it("shows both places, and other devices without where they are", () => {
  render(<PlacesPane />);
  expect(screen.getByText(/Lisbon, Portugal, measured just now/)).toBeVisible();
  expect(screen.getByText("Not known: nobody has said it.")).toBeVisible();
  const others = screen.getByRole("list", { name: "Other devices" });
  expect(within(others).getByText(/an iPhone/)).toBeVisible();
  expect(others).not.toHaveTextContent("Lisbon");
});

it("asks the system only after the press, and says a no in plain words", async () => {
  tell.mockResolvedValue("denied");
  render(<PlacesPane />);
  expect(tell).not.toHaveBeenCalled();
  await userEvent.click(screen.getByRole("button", { name: "Use where I am" }));
  expect(tell).toHaveBeenCalledWith({ ask: true });
  expect(screen.getByText(/This browser doesn't let this page know/)).toBeVisible();
});

it("switches, forgets one device and tells no other program", async () => {
  render(<PlacesPane />);
  await userEvent.click(screen.getByRole("switch", { name: "Use it for my jobs and alerts" }));
  expect(change).toHaveBeenLastCalledWith({ what: "switch", jobs: true });
  await userEvent.click(screen.getByRole("switch", { name: "Tell other programs the workspace's town" }));
  expect(change).toHaveBeenLastCalledWith({ what: "tell-others", tell: false });
  await userEvent.click(
    within(screen.getByRole("list", { name: "Other devices" })).getByRole("button", { name: "Forget" }),
  );
  expect(change).toHaveBeenLastCalledWith({ what: "forget", device: "phone" });
  await userEvent.click(screen.getByRole("switch", { name: "Know where I am" }));
  expect(change).toHaveBeenLastCalledWith({ what: "switch", know: false });
});

it("forgets one's own place until the press, which also switches it on", async () => {
  const { unmount } = render(<PlacesPane />);
  await userEvent.click(screen.getAllByRole("button", { name: "Forget" })[0] as HTMLElement);
  expect(change).toHaveBeenLastCalledWith({ what: "forget" });
  expect(switchedOff.get()).toBe(true);
  await userEvent.click(screen.getByRole("button", { name: "Use where I am" }));
  expect(switchedOff.get()).toBe(false);
  expect(tell).toHaveBeenLastCalledWith({ ask: true });
  unmount();
  view.data = places({ devices: [{ id: "own", name: "this browser", this: true, know: false, jobs: false }] });
  render(<PlacesPane />);
  await userEvent.click(screen.getByRole("button", { name: "Use where I am" }));
  expect(change).toHaveBeenLastCalledWith({ what: "switch", know: true });
  expect(tell).toHaveBeenLastCalledWith({ ask: true, after: expect.any(Promise) });
});

it("says one place once, and nothing at an hz without places", () => {
  view.data = places({ together: true });
  const { unmount } = render(<PlacesPane />);
  expect(screen.getByText("The same place as you.")).toBeVisible();
  unmount();
  view.data = undefined;
  expect(render(<PlacesPane />).container).toBeEmptyDOMElement();
});

it("says whose names of towns these are, and of the map online only where one is from there", () => {
  view.data = places({ towns: true });
  const { unmount } = render(<PlacesPane />);
  expect(screen.getByText("Names of towns: GeoNames (geonames.org), CC BY 4.0.")).toBeVisible();
  unmount();
  const credit = "© OpenStreetMap contributors";
  view.data = places({
    towns: true,
    workspace: { note: "Vilar Velho, Portugal, set by hand.", place: { ...lisbon, town: "Vilar Velho", credit } },
  });
  render(<PlacesPane />);
  expect(screen.getByText(/CC BY 4\.0; © OpenStreetMap contributors \(openstreetmap\.org\/copyright\)/)).toBeVisible();
});

it("says that a town just typed is being looked for", () => {
  const { rerender } = render(<PlacesPane looking />);
  expect(screen.getByText("Looking for the town…")).toBeVisible();
  rerender(<PlacesPane />);
  expect(screen.getByText("Not known: nobody has said it.")).toBeVisible();
});

it("comes into view for a link that names it, and stays where it is otherwise", () => {
  const scroll = vi.fn();
  Element.prototype.scrollIntoView = scroll;
  window.history.replaceState({}, "", "/?settings=you");
  render(<PlacesPane />).unmount();
  expect(scroll).not.toHaveBeenCalled();
  window.history.replaceState({}, "", "/?settings=system.place");
  render(<PlacesPane />);
  expect(scroll).toHaveBeenCalledOnce();
  window.history.replaceState({}, "", "/");
});
