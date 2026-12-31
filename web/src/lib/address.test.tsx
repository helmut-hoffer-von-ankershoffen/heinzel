// A change of the address keeps what was changed a moment before, also while that is not drawn yet.
import { act, fireEvent, render, screen } from "@testing-library/react";
import { type ComponentType, Suspense } from "react";
import { createMemoryRouter, useNavigate } from "react-router";
import { RouterProvider } from "react-router/dom";
import { beforeEach, expect, it } from "vitest";
import { useNewestParams, useSearchParams } from "./address";
import { useOpenChat } from "./chatIntent";

const helmi = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";

/** The part "Done" of the app: it is still being loaded until `loaded` is true. */
let loaded = false;
let load = () => {};
let loading = Promise.resolve();
beforeEach(() => {
  loaded = false;
  loading = new Promise((resolve) => {
    load = () => {
      loaded = true;
      resolve();
    };
  });
});
function Done() {
  if (!loaded) throw loading;
  return <p>Done is here</p>;
}

// The buttons are what stands on the screen: a press on one meets the address that is drawn, as every handler does.
function Page() {
  const [params, setParams] = useSearchParams();
  const newest = useNewestParams();
  const [navigate, openChat] = [useNavigate(), useOpenChat()];
  const set = (name: string, value: string) =>
    setParams((now) => {
      now.set(name, value);
      return now;
    });
  const ways = {
    tab: () => set("inside", "done"),
    link: () => set("chat", helmi),
    "open the chat": () => openChat(helmi),
    leave: () => void navigate({ pathname: "/other", search: newest().toString() }),
    both: () => {
      set("chat", helmi);
      set("inside", "done");
    },
  };
  return (
    <>
      {Object.entries(ways).map(([name, press]) => (
        <button key={name} type="button" onClick={press}>
          {name}
        </button>
      ))}
      {params.get("inside") === "done" ? <Done /> : <p>Customize</p>}
    </>
  );
}

function show(Element: ComponentType) {
  const element = (
    <Suspense fallback="Loading">
      <Element />
    </Suspense>
  );
  const router = createMemoryRouter([{ path: "*", element }], { initialEntries: ["/?kept=1"] });
  render(<RouterProvider router={router} />);
  return router;
}
const press = (name: string) => act(async () => void fireEvent.click(screen.getByRole("button", { name })));

it.each(["link", "open the chat", "leave"])("keeps the tab somebody opened, still being loaded: %s", async (way) => {
  const router = show(Page);
  await press("tab");
  expect(screen.getByText("Customize")).toBeInTheDocument(); // the older address is still drawn
  await press(way);
  await act(async () => load());
  expect(await screen.findByText("Done is here")).toBeInTheDocument();
  const { pathname, search } = router.state.location;
  expect(pathname).toBe(way === "leave" ? "/other" : "/");
  expect(search).toBe(`?kept=1&inside=done${way === "leave" ? "" : `&chat=${helmi}`}`);
});

it("keeps both of two changes made with one press", async () => {
  const router = show(Page);
  await press("both");
  expect(router.state.location.search).toBe(`?kept=1&chat=${helmi}&inside=done`);
});
