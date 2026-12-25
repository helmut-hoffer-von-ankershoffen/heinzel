// One rule for every line at the bottom that opens on pointing: pointing shows its pane, a press keeps it open, the
// next press closes it, and it then stays closed until the pointer comes again.
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { shell } from "@/test/fixtures";
import { mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";

const entry = (slot: "sidebar" | "footer") => ({
  id: "example:waiting",
  module: "example",
  name: "waiting",
  order: 500,
  refresh: 60,
  slots: { [slot]: true },
  problem: null,
  item: {
    text: "7 wait for you",
    tone: "warn",
    icon: "video",
    detail: [{ text: "Seven drafts wait", tone: "warn" }],
    actions: [{ label: "Answer them", icon: "list-checks", effect: { kind: "navigate", path: "/doctor" } }],
  },
});

async function line(slot: "sidebar" | "footer") {
  mockApi({ ...shell, "/api/system/ui/status": [entry(slot)] });
  const { router } = renderAt("/profile");
  const user = userEvent.setup();
  const button = await screen.findByRole("button", { name: /^7 wait for you/ });
  return { user, button, router };
}
const answer = () => screen.queryByRole("button", { name: "Answer them" });

describe.each(["sidebar", "footer"] as const)("a line of the %s that opens on pointing", (slot) => {
  it("stays open on the first press and closes on the second, though the pointer rests on it", async () => {
    const { user, button } = await line(slot);
    await user.hover(button);
    await waitFor(() => expect(answer()).toBeInTheDocument());
    await user.click(button);
    expect(answer()).toBeInTheDocument();
    expect(button).toHaveAttribute("aria-expanded", "true");
    await user.click(button);
    await waitFor(() => expect(answer()).not.toBeInTheDocument());
    await user.pointer({ target: button, coords: { x: 3, y: 3 } });
    expect(answer()).not.toBeInTheDocument();
    // Gone away and come back, the pointer shows it as before.
    await user.unhover(button);
    await user.hover(button);
    await waitFor(() => expect(answer()).toBeInTheDocument());
  });

  it("stays closed after Escape until the pointer comes again", async () => {
    const { user, button } = await line(slot);
    await user.hover(button);
    await waitFor(() => expect(answer()).toBeInTheDocument());
    await user.keyboard("{Escape}");
    expect(answer()).not.toBeInTheDocument();
    await user.pointer({ target: button, coords: { x: 3, y: 3 } });
    expect(answer()).not.toBeInTheDocument();
    await user.unhover(button);
    await user.hover(button);
    await waitFor(() => expect(answer()).toBeInTheDocument());
  });

  it("opens and closes tap by tap on a touch screen", async () => {
    const { user, button } = await line(slot);
    const tap = () => user.pointer({ target: button, keys: "[TouchA]" });
    await tap();
    expect(answer()).toBeInTheDocument();
    await tap();
    expect(answer()).not.toBeInTheDocument();
    await tap();
    expect(answer()).toBeInTheDocument();
  });

  it("keeps a pressed pane when the pointer goes, and closes it on a press elsewhere", async () => {
    const { user, button } = await line(slot);
    await user.click(button);
    await user.unhover(button);
    await new Promise((resolve) => setTimeout(resolve, 250));
    expect(answer()).toBeInTheDocument();
    await user.click(screen.getByRole("main"));
    await waitFor(() => expect(answer()).not.toBeInTheDocument());
  });

  it("opens with the keyboard, and what it opens closes it", async () => {
    const { user, button, router } = await line(slot);
    button.focus();
    await waitFor(() => expect(answer()).toBeInTheDocument());
    await user.keyboard("{Enter}");
    expect(answer()).toBeInTheDocument();
    await user.click(within(document.body).getByRole("button", { name: "Answer them" }));
    await waitFor(() => expect(answer()).not.toBeInTheDocument());
    expect(router.state.location.pathname).toBe("/doctor");
  });
});
