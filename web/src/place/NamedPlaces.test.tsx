import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { SchemaNamedPlacesView } from "@/api/client";
import { NamedPlaces } from "./NamedPlaces";

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock("@/api/client", () => ({ api: { GET: get, POST: post }, unwrap: (answer: unknown) => answer }));

const home = {
  id: "p-home",
  name: "Home",
  km: 1,
  where: "Lisbon, Portugal",
  rough: false,
  point: "point-1",
  known: new Date(Date.now() - 60_000).toISOString(),
  held: ["an iPhone"],
  tasks: ["Log my comings"],
};
const parents = {
  ...home,
  id: "p-parents",
  name: "Parents",
  km: 8,
  where: "Porto, Portugal",
  rough: true,
  held: [],
  tasks: [],
};
const view = (more: object = {}) =>
  ({
    on: true,
    places: [home, parents],
    tells: null,
    missing: "",
    wished: 0,
    watched: 0,
    ...more,
  }) as SchemaNamedPlacesView;

const shown = () =>
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <NamedPlaces />
    </QueryClientProvider>,
  );
const inApp = (place: object) => {
  (window as { heinzelDesktop?: object }).heinzelDesktop = { clientFlavor: "native", place };
};

beforeEach(() => {
  get.mockResolvedValue(view());
  post.mockResolvedValue(view());
});
afterEach(() => {
  vi.clearAllMocks();
  delete (window as { heinzelDesktop?: object }).heinzelDesktop;
});

it("says of each place its name, distance, since when, and which device has its middle", async () => {
  shown();
  const first = await screen.findByRole("listitem", { name: "Home" });
  expect(first).toHaveTextContent(/Lisbon, Portugal · 1 km around it counts as there · set (today|yesterday) at/);
  expect(first).toHaveTextContent("Its exact middle is on an iPhone.");
  expect(first).toHaveTextContent("For: “Log my comings”");
  const other = screen.getByRole("listitem", { name: "Parents" });
  expect(other).toHaveTextContent("8 km around it");
  expect(other).toHaveTextContent("Only as exact as the town");
});

it("changes name and distance, and tells the app", async () => {
  const changed = vi.fn();
  inApp({ changed });
  shown();
  await userEvent.click(await screen.findByRole("button", { name: "Change Home" }));
  await userEvent.clear(screen.getByRole("textbox", { name: "Name" }));
  await userEvent.type(screen.getByRole("textbox", { name: "Name" }), "Flat");
  await userEvent.selectOptions(screen.getByRole("combobox"), "500 m");
  await userEvent.click(screen.getByRole("button", { name: "Save" }));
  const body = { place: "p-home", name: "Flat", km: 0.5 };
  expect(post).toHaveBeenCalledExactlyOnceWith("/system/place/change-named", { body });
  await waitFor(() => expect(screen.queryByRole("textbox")).toBeNull());
  expect(changed).toHaveBeenCalled();
});

it("names the tasks before it forgets a place they need, and brings it back", async () => {
  shown();
  await userEvent.click(await screen.findByRole("button", { name: "Forget Home" }));
  expect(post).not.toHaveBeenCalled();
  const asked = screen.getByRole("alert");
  expect(asked).toHaveTextContent("Needed for: “Log my comings”. Without this place they may miss");
  post.mockResolvedValue(view({ places: [parents] }));
  await userEvent.click(within(asked).getByRole("button", { name: "Forget" }));
  expect(post).toHaveBeenLastCalledWith("/system/place/forget-named", { body: { place: "p-home", sure: true } });
  expect(await screen.findByText("“Home” was forgotten.")).toBeVisible();
  post.mockResolvedValue(view());
  await userEvent.click(screen.getByRole("button", { name: "Undo" }));
  const body = { place: "p-home", name: "Home", km: 1, point: "point-1" };
  expect(post).toHaveBeenLastCalledWith("/system/place/restore-named", { body });
  expect(await screen.findByRole("listitem", { name: "Home" })).toBeVisible();
  expect(screen.queryByText("“Home” was forgotten.")).toBeNull();
});

it("forgets one that no task needs at once, and says hz's own words when that fails", async () => {
  post.mockRejectedValue(new Error("There is no such place"));
  shown();
  await userEvent.click(await screen.findByRole("button", { name: "Forget Parents" }));
  expect(post).toHaveBeenLastCalledWith("/system/place/forget-named", { body: { place: "p-parents", sure: false } });
  expect(await screen.findByRole("alert")).toHaveTextContent("There is no such place");
});

it("asks for more only in an app that can, after the press, and then says that it is on", async () => {
  const always = vi.fn().mockResolvedValue("always");
  inApp({ may: async () => "open", always });
  const tells = { name: "an iPhone", this: true, heard: home.known, since: home.known };
  get.mockResolvedValue(view({ tells, missing: "Your iPhone tells it only while the Heinzel app is open there" }));
  shown();
  const button = await screen.findByRole("button", { name: "Also when the app is closed" });
  expect(screen.getByRole("status")).toHaveTextContent("only while the Heinzel app is open");
  expect(screen.getByText(/^This device tells now when you come and go\. It began/)).toBeVisible();
  expect(always).not.toHaveBeenCalled();
  await userEvent.click(button);
  expect(await screen.findByText("This app tells it also when it is closed.")).toBeVisible();
  expect(screen.queryByRole("button", { name: "Also when the app is closed" })).toBeNull();
});

it("opens the system's settings where the system said no", async () => {
  const settings = vi.fn().mockResolvedValue(null);
  inApp({ may: async () => "not-precise", always: vi.fn(), settings });
  shown();
  await userEvent.click(await screen.findByRole("button", { name: "Open the system's settings" }));
  expect(settings).toHaveBeenCalledOnce();
});

it("has no such button in a browser, and says in words what is missing", async () => {
  get.mockResolvedValue(view({ missing: "No app tells yet when you come and go" }));
  shown();
  expect(await screen.findByRole("status")).toHaveTextContent("No app tells yet when you come and go.");
  expect(screen.queryByRole("button", { name: "Also when the app is closed" })).toBeNull();
});

it("switched off, it lists the places to forget and nothing else to press", async () => {
  get.mockResolvedValue(view({ on: false }));
  shown();
  expect(await screen.findByText(/is switched off/)).toBeVisible();
  expect(screen.queryByRole("button", { name: "Change Home" })).toBeNull();
  expect(screen.getByRole("button", { name: "Forget Home" })).toBeVisible();
});

it("says how to name the first one", async () => {
  get.mockResolvedValue(view({ places: [] }));
  shown();
  expect(await screen.findByText(/Tell your Heinzel “I'm at home now/)).toBeVisible();
});
