// Where the person is, behind the plus (ADR 0251, 0264): the press that shares it, what came of it, the page with "I'm
// at home" and Undo, and the press that ends it. A real browser walks through it in web/e2e/places.mjs.
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { Providers, queryClient } from "@/app/providers";
import { switchedOff } from "@/place/device";
import { PlacesPane } from "@/place/Places";
import { startAgain } from "@/place/where";
import { expectAccessible, mockApi } from "@/test/render";
import AddMenu from "./AddMenu";

const LISBON = {
  town: "Lisbon",
  region: "Lisbon",
  country: "Portugal",
  near: false,
  latitude: 38.72,
  longitude: -9.14,
};
const HOME = {
  ...{ id: "p-home", name: "Home", km: 1, where: "Porto, Portugal", rough: false, point: "point-old" },
  ...{ known: "2026-12-28T12:00:00Z", held: [], tasks: [] },
};

/** An hz that knows a place once it was told one, and keeps the names. */
function hz({ shared = false, named = [HOME] as object[], on = true } = {}) {
  const now = { shared, know: true, named, kept: true };
  const show = () => ({
    you: now.shared
      ? { known: true, place: LISBON, note: "Lisbon, Portugal, from a browser." }
      : { known: false, place: null, note: "Not known: this device has not said it." },
    workspace: { note: "Not known.", place: null, clock: "Europe/Lisbon" },
    ...{ together: false, tell_others: false, towns: false },
    devices: [{ id: "own", name: "a browser", this: true, know: now.know, jobs: false, used: null }],
  });
  const list = () => ({ on, places: now.named, tells: null, missing: "", wished: 0, watched: 0 });
  const told: [string, unknown][] = [];
  /** What was sent, kept for the test. */
  const read = async <T,>(request: Request): Promise<T> => {
    const body = (await request.json()) as T;
    told.push([request.url, body]);
    return body;
  };
  mockApi({
    "/api/heinzel/tool-places": { places: [], hidden: [], machine: "a Mac", here: true },
    "/api/system/place/show": show,
    "/api/system/place/named": list,
    "/api/system/place/switch": async (request: Request) => {
      now.know = (await read<{ know: boolean }>(request)).know;
      now.shared &&= now.know;
      return show();
    },
    "/api/_web/place/mine": async (request: Request) => {
      now.shared = (await read<{ word: string }>(request)).word === "given";
      return { know: now.kept };
    },
    "/api/system/place/name-here": async (request: Request) => {
      const { name } = await read<{ name: string }>(request);
      if (name === "here") return { status: 400, body: { error: "“here” means something else in hz" } };
      const old = now.named.find((each) => (each as typeof HOME).name === name);
      const set = { ...HOME, id: `p-${name}`, ...old, name, where: "Lisbon, Portugal", point: `point-${name}` };
      now.named = [...now.named.filter((each) => each !== old), set];
      return list();
    },
    "/api/system/place/restore-named": async (request: Request) => {
      await read(request);
      now.named = named;
      return list();
    },
    "/api/system/place/forget-named": async (request: Request) => {
      await read(request);
      now.named = named;
      return list();
    },
  });
  const sent = (path: string) => told.filter(([to]) => to.endsWith(path)).map(([, body]) => body);
  return { sent };
}

const locate = vi.fn();
const gives = () =>
  locate.mockImplementation((done) =>
    done({ coords: { latitude: 38.7223, longitude: -9.1393, accuracy: 40 }, timestamp: Date.now() }),
  );
const refuses = () => locate.mockImplementation((_, no) => no({ code: 1, PERMISSION_DENIED: 1 }));

const inApp = (place: object) =>
  Object.assign(window, { heinzelDesktop: { clientFlavor: "native", place: { id: "app-of-a-test", ...place } } });

function shown({ settings = false } = {}) {
  const anchor = { current: document.body.appendChild(document.createElement("button")) };
  anchor.current.dataset.anchor = "";
  const nothing = () => {};
  return render(
    <Providers client={queryClient()}>
      <MemoryRouter>
        {settings && <PlacesPane />}
        <AddMenu
          {...{ sessionId: "hz-1", name: "Pip", open: true, picked: undefined, anchor, onClose: nothing }}
          {...{ onChoose: nothing, onScreenshot: nothing, onFiles: nothing, onPick: nothing, onDone: nothing }}
        />
      </MemoryRouter>
    </Providers>,
  );
}
const share = () => screen.findByRole("menuitem", { name: "Share where I am" });
const sharing = () => screen.findByRole("menuitem", { name: /^Where I am/ });
const said = () => document.querySelector("[data-place-said]")?.textContent;
async function page() {
  await userEvent.click(await sharing());
  return within(await screen.findByRole("dialog", { name: "Where I am" }));
}

beforeEach(() => {
  sessionStorage.setItem("hz.token", "session-of-a-test");
  localStorage.clear();
  startAgain();
  vi.stubGlobal("isSecureContext", true);
  Object.defineProperty(navigator, "geolocation", { configurable: true, value: { getCurrentPosition: locate } });
  gives();
});
afterEach(() => {
  delete (window as { heinzelDesktop?: object }).heinzelDesktop;
  vi.unstubAllGlobals();
  vi.clearAllMocks();
  sessionStorage.clear();
  for (const anchor of document.querySelectorAll("[data-anchor]")) anchor.remove();
});

it("asks the system in the press and not before, then says so with the town, here and in Settings", async () => {
  let answer = () => {};
  locate.mockImplementation((done) => {
    answer = () => done({ coords: { latitude: 38.7223, longitude: -9.1393, accuracy: 40 }, timestamp: Date.now() });
  });
  const { sent } = hz();
  const { container } = shown({ settings: true });
  const button = await share();
  expect(locate).not.toHaveBeenCalled();
  button.click(); // no await between the press and the question
  expect(locate).toHaveBeenCalledOnce();
  await waitFor(() => expect(said()).toBe("Asking this device where it is…"));
  await act(async () => answer());
  const line = await sharing();
  expect(line).toHaveTextContent("shared · Lisbon");
  expect(line).toBe(button); // the focus stays where the press was
  expect(screen.getAllByText("Lisbon, Portugal, from a browser.").length).toBeGreaterThan(0);
  expect(sent("/place/mine")).toEqual([
    expect.objectContaining({
      word: "given",
      pressed: true,
      place: expect.objectContaining({ latitude: 38.72, longitude: -9.14 }),
    }),
  ]);
  await expectAccessible(container);
});

it("says what came of it in the words of Settings", async () => {
  refuses();
  hz();
  const { unmount } = shown();
  await userEvent.click(await share());
  await waitFor(() => expect(said()).toMatch(/This browser doesn't let this page know where you are/));
  expect(screen.getByRole("status")).toHaveTextContent("This browser doesn't let this page know");
  unmount();

  vi.stubGlobal("isSecureContext", false);
  const insecure = shown();
  await userEvent.click(await share());
  await waitFor(() => expect(said()).toBe("This address is not secure, so the browser gives no place."));
  insecure.unmount();
});

it("in the app: a no leads to the system's settings, and one that is too old says so", async () => {
  const settings = vi.fn();
  inApp({ now: async () => ({ word: "denied" }), settings });
  hz();
  const { unmount } = shown();
  await userEvent.click(await share());
  await userEvent.click(await screen.findByRole("menuitem", { name: "Open the system's settings" }));
  expect(settings).toHaveBeenCalledOnce();
  expect(said()).toBe("Location is off for Heinzelmännchen on this device.");
  unmount();

  inApp({});
  shown();
  await userEvent.click(await share());
  expect(said()).toBe("Update the app so that it can say where you are.");
  expect(locate).not.toHaveBeenCalled();
});

it("ends the sharing with one press, by the switch of Settings", async () => {
  const { sent } = hz({ shared: true });
  shown({ settings: true });
  const { getByRole } = await page();
  await userEvent.click(getByRole("button", { name: "Stop sharing from this device" }));
  await share();
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  expect(sent("/place/switch")).toEqual([{ know: false, jobs: null, device: null }]);
  expect(switchedOff.get()).toBe(true);
  expect(screen.getByRole("switch", { name: "Know where I am" })).not.toBeChecked();
  // The same press as before begins it again, and switches it on.
  await userEvent.click(await share());
  await sharing();
  expect(switchedOff.get()).toBe(false);
});

it("sets home to where one is now, says what it was before, and takes it back", async () => {
  const { sent } = hz({ shared: true });
  shown();
  const { getByRole, findByText, findByRole } = await page();
  await userEvent.click(await findByRole("button", { name: "I’m at home" }));
  expect(locate).toHaveBeenCalled(); // measured anew, for one may have come home just now
  const words = await findByText(/“Home” is here now: Lisbon, Portugal\. 1 km around it counts as there\./);
  expect(words).toHaveTextContent("It was Porto, Portugal before.");
  expect(words).toHaveTextContent("only exact to about a kilometre");
  await userEvent.click(getByRole("button", { name: "Undo" }));
  await findByText("Undone.");
  expect(sent("/place/restore-named")).toEqual([{ place: "p-home", name: "Home", km: 1, point: "point-old" }]);
});

it("takes any other name, with Enter, and Undo forgets what was not there before", async () => {
  const { sent } = hz({ shared: true });
  shown();
  const { getByRole, findByText, findByRole } = await page();
  await userEvent.click(await findByRole("button", { name: "I’m somewhere else…" }));
  const field = getByRole("textbox", { name: "What do you call this place?" });
  expect(field).toHaveFocus();
  await userEvent.type(field, "Garden{Enter}");
  await findByText(/“Garden” is here now/);
  expect(getByRole("button", { name: "I’m somewhere else…" })).toHaveFocus();
  await userEvent.click(getByRole("button", { name: "Undo" }));
  await findByText("Undone.");
  expect(sent("/place/forget-named")).toEqual([{ place: "p-Garden", sure: false }]);
});

it("says why a place could not be set, and then offers no Undo", async () => {
  hz({ shared: true });
  shown();
  const { getByRole, findByRole, queryByRole } = await page();
  await userEvent.click(await findByRole("button", { name: "I’m somewhere else…" }));
  await userEvent.type(getByRole("textbox"), "here{Enter}");
  expect(await findByRole("alert")).toHaveTextContent("means something else in hz");
  expect(queryByRole("button", { name: "Undo" })).not.toBeInTheDocument();
});

it("names no place while that is switched off, and has no line where hz knows no places", async () => {
  hz({ shared: true, on: false });
  const { unmount } = shown();
  const { findByRole, queryByRole } = await page();
  await findByRole("button", { name: "Stop sharing from this device" });
  expect(queryByRole("button", { name: "I’m at home" })).not.toBeInTheDocument();
  unmount();
  mockApi({ "/api/heinzel/tool-places": { places: [], hidden: [], machine: "a Mac", here: true } });
  shown();
  await screen.findByRole("menuitem", { name: /Connectors/ });
  expect(screen.queryByRole("menuitem", { name: /where I am/ })).not.toBeInTheDocument();
});
