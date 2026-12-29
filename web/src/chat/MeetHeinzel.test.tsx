// Meet your first Heinzelmännchen: the look editor by part and by list, Surprise me and Undo, the mission, a11y.

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it } from "vitest";
import { expectAccessible, mockApi } from "@/test/render";
import { MeetHeinzel } from "./MeetHeinzel";

const helmi = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";

function show(onCreated: (id: string) => void = () => {}) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MeetHeinzel onCreated={onCreated} />
    </QueryClientProvider>,
  );
}

const nameField = () => screen.getByLabelText("What do you call it?") as HTMLInputElement;
/** The figure as drawn. React sets an attribute that comes back last, so its attributes are compared in one order. */
const figure = () => {
  const drawn = document.querySelector("svg[role=img]");
  const attributes = [...(drawn?.attributes ?? [])].map(({ name, value }) => `${name}=${value}`).sort();
  return `${attributes.join(" ")} ${drawn?.innerHTML ?? ""}`;
};

afterEach(() => {
  localStorage.clear();
});

describe("Meet your first Heinzelmännchen", () => {
  it("suggests a name, and Surprise me changes the look every time, with Undo", async () => {
    const user = userEvent.setup();
    show();
    expect(nameField().value).toBe("Helmi");
    expect(screen.getByRole("button", { name: "Undo" })).toBeDisabled();
    const looks = [figure()];
    for (const _ of [1, 2, 3, 4, 5, 6]) {
      // Serial on purpose: each click must differ from the look the one before left.
      await user.click(screen.getByRole("button", { name: "Surprise me" }));
      const now = figure();
      expect(now).not.toBe(looks[looks.length - 1]);
      looks.push(now);
      if (looks.length === 2) expect(nameField().value).not.toBe("Helmi");
    }
    await user.click(screen.getByRole("button", { name: "Undo" }));
    expect(figure()).toBe(looks[5]);
    // Undo steps are serial on purpose: each click changes the button and the figure the next one sees.
    for (const _ of [4, 3, 2, 1, 0]) await user.click(screen.getByRole("button", { name: "Undo" }));
    expect(figure()).toBe(looks[0]);
    expect(nameField().value).toBe("Helmi");
    expect(screen.getByRole("button", { name: "Undo" })).toBeDisabled();
  });

  it("keeps a name you typed through Surprise me and Undo", async () => {
    const user = userEvent.setup();
    show();
    await user.clear(nameField());
    await user.type(nameField(), "Ada");
    await user.click(screen.getByRole("button", { name: "Surprise me" }));
    expect(nameField().value).toBe("Ada");
    await user.click(screen.getByRole("button", { name: "Undo" }));
    expect(nameField().value).toBe("Ada");
  });

  it("changes a part by clicking the figure, and the same part by the list", async () => {
    const user = userEvent.setup();
    show();
    const before = figure();
    await user.click(screen.getByRole("radio", { name: "Change the hat" }));
    expect(screen.getByRole("radio", { name: "Change the hat" })).toHaveAttribute("aria-checked", "true");
    const hats = screen.getByRole("radiogroup", { name: "Hat" });
    await user.click(within(hats).getByRole("radio", { name: "Blue" }));
    expect(within(hats).getByRole("radio", { name: "Blue" })).toBeChecked();
    const afterHat = figure();
    expect(afterHat).not.toBe(before);
    const list = screen.getByRole("radiogroup", { name: "What to change" });
    await user.click(within(list).getByRole("radio", { name: "Figure" }));
    const round = within(screen.getByRole("radiogroup", { name: "Figure" })).getByRole("radio", { name: "Round" });
    await user.click(round);
    expect(round).toBeChecked();
    expect(figure()).not.toBe(afterHat);
    await user.click(within(list).getByRole("radio", { name: "Extras" }));
    await user.click(screen.getByRole("checkbox", { name: "Scarf" }));
    expect(screen.getByRole("checkbox", { name: "Scarf" })).toBeChecked();
    expect(figure()).toContain("with a scarf".replace("with a ", "wearing a "));
  });

  it("chooses the hair, another kind of hat, a pattern and the colour of the trousers", async () => {
    const user = userEvent.setup();
    show();
    const list = within(screen.getByRole("radiogroup", { name: "What to change" }));
    const choose = async (group: string, choice: string) => {
      const radio = within(screen.getByRole("radiogroup", { name: group })).getByRole("radio", { name: choice });
      await user.click(radio);
      expect(radio).toBeChecked();
    };
    await choose("Kind of hat", "Top hat");
    await user.click(list.getByRole("radio", { name: "Hair" }));
    await choose("Hairstyle", "Braids");
    await choose("Hair colour", "Black");
    await user.click(list.getByRole("radio", { name: "Shirt" }));
    await choose("Pattern", "Dots");
    await user.click(list.getByRole("radio", { name: "Trousers" }));
    await choose("Trousers", "Red-brown");
    // Each stays while another part is open.
    await user.click(list.getByRole("radio", { name: "Hat" }));
    expect(screen.getByRole("radio", { name: "Top hat" })).toBeChecked();
  });

  it("moves between the parts with the arrow keys, one tab stop per group", async () => {
    const user = userEvent.setup();
    show();
    const list = screen.getByRole("radiogroup", { name: "What to change" });
    const parts = within(list).getAllByRole("radio");
    expect(parts.map((radio) => radio.tabIndex)).toEqual([0, ...Array<number>(8).fill(-1)]);
    parts[0]?.focus();
    await user.keyboard("{ArrowDown}");
    // The figure is too small for a place for the hair: Tab stops at its first part, and none of them is chosen.
    expect(within(list).getByRole("radio", { name: "Hair" })).toHaveFocus();
    const first = screen.getByRole("radio", { name: "Change the hat" });
    expect([first.tabIndex, first.getAttribute("aria-checked")]).toEqual([0, "false"]);
    await user.keyboard("{ArrowDown}");
    const beard = within(list).getByRole("radio", { name: "Beard" });
    expect(beard).toHaveFocus();
    expect(beard).toHaveAttribute("aria-checked", "true");
    expect(beard.tabIndex).toBe(0);
    expect(screen.getByRole("radio", { name: "Change the beard" })).toHaveAttribute("aria-checked", "true");
    await user.keyboard("{ArrowUp}{ArrowUp}{ArrowUp}");
    expect(within(list).getByRole("radio", { name: "Extras" })).toHaveFocus();
    await user.keyboard("{Home}");
    expect(within(list).getByRole("radio", { name: /^Hat/ })).toHaveFocus();
    const figureParts = screen.getByRole("radiogroup", { name: "The parts of the figure" });
    within(figureParts).getByRole("radio", { name: "Change the hat" }).focus();
    await user.keyboard("{End}");
    expect(within(figureParts).getByRole("radio", { name: "Change the trousers" })).toHaveFocus();
    expect(within(list).getByRole("radio", { name: "Trousers" })).toHaveAttribute("aria-checked", "true");
  });

  const made = { session_id: helmi, heinzel_id: helmi, name: "Helmi", messages: [] };

  it("saves what it is there for, in your own words or a suggestion you change", async () => {
    const { calls } = mockApi({
      "/api/heinzel/new-chat": made,
      "/api/heinzel/set-role": { session_id: helmi },
      "/api/heinzel/sessions": { sessions: [] },
    });
    const user = userEvent.setup();
    const created: string[] = [];
    show((id) => created.push(id));
    const why = screen.getByRole("textbox", { name: "What is it there for?" });
    expect(why).toHaveValue("");
    await user.click(screen.getByRole("button", { name: "Keep my day in order." }));
    await user.type(why, " Mornings first.");
    await user.click(screen.getByRole("button", { name: "Start" }));
    await waitFor(() => expect(created).toEqual([helmi]));
    const role = calls.find((call) => call.url.endsWith("/heinzel/set-role"));
    expect(await role?.json()).toEqual({ session_id: helmi, role: "Keep my day in order. Mornings first." });
  });

  it("makes no second Heinzel when only what it is there for was not saved", async () => {
    let works = false;
    const { calls } = mockApi({
      "/api/heinzel/new-chat": made,
      "/api/heinzel/set-role": () => (works ? { session_id: helmi } : { status: 503, body: { error: "away" } }),
      "/api/heinzel/sessions": { sessions: [] },
    });
    const user = userEvent.setup();
    const created: string[] = [];
    show((id) => created.push(id));
    await user.click(screen.getByRole("button", { name: "Keep my day in order." }));
    await user.click(screen.getByRole("button", { name: "Start" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Helmi is there, but what it is there for was not saved.",
    );
    expect(created).toEqual([]);
    expect(screen.getByRole("textbox", { name: "What is it there for?" })).toHaveValue("Keep my day in order.");
    works = true;
    await user.click(screen.getByRole("button", { name: "Save it again" }));
    await waitFor(() => expect(created).toEqual([helmi]));
    expect(calls.filter((call) => call.url.endsWith("/heinzel/new-chat"))).toHaveLength(1);
  });

  it("starts with the look and the name it shows", async () => {
    const bodies: unknown[] = [];
    mockApi({
      "/api/heinzel/new-chat": async (request: Request) => {
        bodies.push(await request.clone().json());
        return { session_id: helmi, heinzel_id: helmi, name: "Helmi", messages: [] };
      },
      "/api/heinzel/sessions": { sessions: [] },
    });
    const user = userEvent.setup();
    const created: string[] = [];
    show((id) => created.push(id));
    await user.click(screen.getByRole("radio", { name: "Change the hat" }));
    await user.click(within(screen.getByRole("radiogroup", { name: "Hat" })).getByRole("radio", { name: "Teal" }));
    await user.click(screen.getByRole("button", { name: "Start" }));
    await screen.findByRole("button", { name: "Start" });
    expect(created).toEqual([helmi]);
    expect(bodies[0]).toMatchObject({ name: "Helmi", appearance: { hat: "teal", age: "grown" } });
  });

  it.each([375, 1440])("has no accessibility violations at %i px", async (width) => {
    window.innerWidth = width;
    const { container } = show();
    await expectAccessible(container);
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "Surprise me" }));
    await expectAccessible(container);
  });
});
