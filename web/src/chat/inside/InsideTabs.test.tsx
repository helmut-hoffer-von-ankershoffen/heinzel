// The three tabs on a Heinzel's own page: the open one is in the address, so a link leads to it and Back goes back.
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider } from "react-router";
import { expect, it, vi } from "vitest";
import { Providers, queryClient } from "@/app/providers";
import { BesideTabs, InsideTabs } from "./InsideTabs";
import { insidePath } from "./parts";

vi.mock("./parts", async (original) => ({ ...(await original<object>()), TABS: ["now", "crew", "done"] }));
vi.mock("./now/Now", () => ({ default: ({ size }: { size: string }) => <p>now, {size}</p> }));
vi.mock("./done/Done", () => ({ default: ({ retired }: { retired: boolean }) => <p>done, {String(retired)}</p> }));
vi.mock("./crew/Crew", () => ({ default: () => <p>crew</p> }));

const id = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";
function show(at: string, retired = false) {
  const router = createMemoryRouter(
    [
      {
        path: "/heinzel/:id",
        element: <InsideTabs sessionId={id} name="Helmi" newest="m1" retired={retired} />,
      },
    ],
    { initialEntries: [at] },
  );
  render(
    <Providers client={queryClient()}>
      <RouterProvider router={router} />
    </Providers>,
  );
  return { router, user: userEvent.setup() };
}

it("opens with Now, keeps the open tab in the address, and Back leads to the one before", async () => {
  const { router, user } = show(`/heinzel/${id}?settings=ai`);
  expect(await screen.findByText("now, page")).toBeInTheDocument();
  await user.click(screen.getByRole("tab", { name: "Crew" }));
  expect(await screen.findByText("crew")).toBeInTheDocument();
  expect(router.state.location.search).toBe("?settings=ai&inside=crew");
  await router.navigate(-1);
  expect(await screen.findByText("now, page")).toBeInTheDocument();
});

it("leads a link to its tab", async () => {
  const scrolls = vi.fn();
  Element.prototype.scrollIntoView = scrolls;
  show(insidePath(id, "crew"));
  expect(await screen.findByText("crew")).toBeInTheDocument();
  expect(scrolls).toHaveBeenCalledOnce();
  delete (Element.prototype as { scrollIntoView?: unknown }).scrollIntoView;
});

it("shows of a retired Heinzel only what it did", async () => {
  show(insidePath(id, "now"), true);
  expect(await screen.findByText("done, true")).toBeInTheDocument();
  expect(screen.queryByRole("tab"), "one alone draws no row").not.toBeInTheDocument();
});

it("moves with the arrow keys beside the chat, and only the open one is there", async () => {
  render(
    <Providers client={queryClient()}>
      <BesideTabs
        {...{ sessionId: id, name: "Helmi", newest: "m1", retired: false, toAll: null }}
        leave={(go) => go}
        now={<p>its room</p>}
      />
    </Providers>,
  );
  const user = userEvent.setup();
  screen.getByRole("tab", { name: "Now" }).focus();
  await user.keyboard("{ArrowRight}");
  expect(screen.getByRole("tab", { name: "Crew" })).toHaveFocus();
  expect(await screen.findByText("crew")).toBeInTheDocument();
  expect(screen.queryByText("its room")).not.toBeInTheDocument();
  await user.keyboard("{Home}");
  expect(screen.getByText("its room")).toBeInTheDocument();
});
