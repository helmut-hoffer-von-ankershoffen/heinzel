import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { expect, it } from "vitest";
import { Providers, queryClient } from "@/app/providers";
import { expectAccessible, mockApi } from "@/test/render";
import type { HeinzelMove } from "@/workspaces/moves";
import { MoveSection } from "./MoveSection";

const HELMI = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";
const LINK = `ws-${"1".repeat(32)}`;
const home: HeinzelMove = {
  way: "here",
  to: "",
  connection: "",
  can_stay: false,
  can_take_back: false,
  says: "",
  homes: [{ connection: LINK, name: "birch", problem: "" }],
  moved_in: null,
};

function show(first: HeinzelMove, then: HeinzelMove = first, heinzels: unknown[] = []) {
  let now = first;
  const press = () => {
    now = then;
    return then;
  };
  const api = mockApi({
    "/api/heinzel/heinzel-move": () => now,
    "/api/heinzel/heinzel-move-start": press,
    "/api/heinzel/heinzel-move-stop": press,
    "/api/heinzel/heinzel-move-allow": press,
    "/api/heinzel/neighbours": { heinzels },
  });
  const { container } = render(
    <Providers client={queryClient()}>
      <MemoryRouter>
        <MoveSection heinzel={HELMI} name="Helmi" />
      </MemoryRouter>
    </Providers>,
  );
  const sent = (path: string) =>
    api.calls
      .find((call) => call.url.endsWith(path))
      ?.clone()
      .json();
  return { sent, container };
}

it("moves it with one press and lets it stay with another", async () => {
  const says = "It moves to birch as soon as it has answered";
  const { sent, container } = show(home, { ...home, way: "waits", to: "birch", can_stay: true, says, homes: [] });
  await userEvent.click(await screen.findByRole("button", { name: "Move to birch" }));
  expect(await screen.findByText(says)).toBeInTheDocument();
  expect(await sent("heinzel-move-start")).toEqual({ heinzel: HELMI, connection: LINK });
  await userEvent.click(screen.getByRole("button", { name: "It stays here" }));
  expect(await sent("heinzel-move-stop")).toEqual({ heinzel: HELMI });
  await expectAccessible(container);
});

it("shows in one list what it was allowed before, and gives what is ready", async () => {
  const shown = "a".repeat(32);
  const { sent } = show({
    ...home,
    moved_in: {
      came_from: "larch",
      at: "2026-12-26T10:00:00Z",
      shown,
      again: [
        { says: "Read your calendar in its jobs", needs: "" },
        { says: "Read your mail in its jobs", needs: "No mailbox is connected yet. Connect one in Settings." },
      ],
    },
  });
  expect(await screen.findByText(/No mailbox is connected yet/)).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Allow what is ready here" }));
  expect(await sent("heinzel-move-allow")).toEqual({ heinzel: HELMI, shown, yes: true });
});

it("says why it can't move there now", async () => {
  show({ ...home, homes: [{ connection: LINK, name: "birch", problem: "birch is not there now" }] });
  expect(await screen.findByText(/birch is not there now/)).toBeInTheDocument();
  expect(screen.queryByRole("button")).not.toBeInTheDocument();
});

it("leads to where it lives now", async () => {
  const says = "It lives on birch now";
  const there = {
    ...{ id: HELMI, name: "Helmi", workspace: "birch", connection: LINK, role: "", mood: "", because: "" },
    ...{ jobs: [], wakes: [], tags: [], follows: [], page: "", look: null, there: true, heard: null },
    ...{ home: "https://birch.example.test:8460", path: `/heinzel/${HELMI}`, as_of: "2026-12-26T14:00:00Z" },
  };
  const gone = { ...home, way: "elsewhere" as const, to: "birch", connection: LINK, says, homes: [] };
  const { container } = show(gone, gone, [there, { ...there, id: `hz-${"1".repeat(26)}`, name: "Otto" }]);
  expect(await screen.findByText(says)).toBeInTheDocument();
  const link = await screen.findByRole("link", { name: /Helmi/ });
  expect(link).toHaveAttribute("href", `https://birch.example.test:8460/heinzel/${HELMI}`);
  expect(screen.queryByText("Otto")).not.toBeInTheDocument();
  await expectAccessible(container);
});
