// The four tabs of "Inside NAME": only the open one is there, and what was being written in Customize stays.
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { expect, it, vi } from "vitest";
import { snapshot } from "@/test/heinzelPage";
import type { InsideTab } from "./parts";
import { InsideTabs } from "./Tabs";

vi.mock("./now/Now", () => ({ default: ({ size }: { size: string }) => <p>now, {size}</p> }));
vi.mock("./done/Done", () => ({ default: ({ retired }: { retired: boolean }) => <p>done, {String(retired)}</p> }));
vi.mock("./crew/Crew", () => ({ default: () => <p>crew</p> }));
vi.mock("./customize/Customize", () => ({ default: () => <textarea aria-label="A job" /> }));

function View({ first = "now", retired = false }: { first?: InsideTab; retired?: boolean }) {
  const [tab, setTab] = useState(first);
  return (
    <InsideTabs
      part={{
        ...{ sessionId: snapshot.session_id, name: "Helmi", size: "beside", newest: "m1", retired },
        ...{ leave: (go) => go, toAll: null },
      }}
      {...{ snapshot, tab, summary: undefined, known: null, chatSeen: true, row: null, openRow: () => {} }}
      onOpen={setTab}
      above={null}
    />
  );
}

it("moves with the arrow keys, and only the open one is there", async () => {
  render(<View />);
  const user = userEvent.setup();
  expect(await screen.findByText("now, beside")).toBeInTheDocument();
  expect(screen.getAllByRole("tab").map((tab) => tab.textContent)).toEqual(["Now", "Done", "Crew", "Customize"]);
  screen.getByRole("tab", { name: "Now" }).focus();
  await user.keyboard("{ArrowRight}{ArrowRight}");
  expect(screen.getByRole("tab", { name: "Crew" })).toHaveFocus();
  expect(await screen.findByText("crew")).toBeInTheDocument();
  expect(screen.queryByText("now, beside")).not.toBeInTheDocument();
  await user.keyboard("{Home}");
  expect(await screen.findByText("now, beside")).toBeInTheDocument();
});

it("keeps what was being written in Customize while another tab is open", async () => {
  render(<View first="customize" />);
  const user = userEvent.setup();
  await user.type(await screen.findByRole("textbox", { name: "A job" }), "Water the pl");
  await user.click(screen.getByRole("tab", { name: "Now" }));
  expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
  await user.click(screen.getByRole("tab", { name: "Customize" }));
  expect(screen.getByRole("textbox", { name: "A job" })).toHaveValue("Water the pl");
});

it("draws no row of tabs for a retired Heinzel", async () => {
  render(<View first="done" retired />);
  expect(await screen.findByText("done, true")).toBeInTheDocument();
  expect(screen.queryByRole("tab")).not.toBeInTheDocument();
});
