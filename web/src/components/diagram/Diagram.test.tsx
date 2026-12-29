import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { Answer } from "@/chat/answer/Answer";
import { OF_A_FILE, Prose } from "@/components/Prose";
import { keepFile } from "@/lib/keepFile";
import { expectAccessible } from "@/test/render";
import type { Ask, Drawn, Undrawn } from "./render";

const drawing = vi.hoisted(() => ({ asked: [] as Ask[], done: new Map<string, unknown>() }));
vi.mock("./draw", async (original) => ({
  ...(await original<typeof import("./draw")>()),
  known: () => null,
  draw: (ask: Ask) => {
    drawing.asked.push(ask);
    return Promise.resolve(drawing.done.get(ask.text) ?? { why: "none" });
  },
}));
vi.mock("@/lib/keepFile", () => ({ keepFile: vi.fn(() => Promise.resolve()) }));
const prefill = vi.hoisted(() => vi.fn());
vi.mock("@/chat/durableDraft", async (original) => ({
  ...(await original<typeof import("@/chat/durableDraft")>()),
  prefillDurableDraft: prefill,
}));

const FLOW = "flowchart TD\n  A --> B\n";
const block = (text = FLOW) => `\`\`\`mermaid\n${text}\`\`\``;
const SVG =
  '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 100" width="200" height="100"><path d="M0 0"/></svg>';
const drawn = (more: Partial<Drawn> = {}): Drawn => ({
  svg: SVG,
  width: 200,
  height: 100,
  title: "",
  about: "",
  ...more,
});
const will = (done: Drawn | Undrawn, text = FLOW) => drawing.done.set(text, done);
const picture = () => document.querySelector("[data-diagram=drawn] img");

beforeEach(() => {
  drawing.asked = [];
  drawing.done.clear();
  prefill.mockClear();
  vi.mocked(keepFile).mockClear();
  vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(424);
  HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) {
    this.open = true;
  };
  HTMLDialogElement.prototype.close ??= function (this: HTMLDialogElement) {
    this.open = false;
  };
});
const show = (node: React.ReactNode) => render(<MemoryRouter>{node}</MemoryRouter>);

describe("a block of Mermaid", () => {
  it.each([
    ["a text", <Prose key="1">{block()}</Prose>],
    [
      "a note",
      <Prose key="2" state="cut">
        {block()}
      </Prose>,
    ],
    [
      "a report on a card",
      <Prose key="3" small>
        {block()}
      </Prose>,
    ],
    [
      "a file",
      <Prose key="4" state="cut" drawn={OF_A_FILE}>
        {block()}
      </Prose>,
    ],
    ["an answer", <Answer key="5" sessionId="hz-1" messageId="m1" text={block()} />],
  ])("is drawn in %s", async (_, node) => {
    will(drawn());
    show(node);
    await waitFor(() => expect(picture()).toHaveAttribute("src", expect.stringMatching(/^data:image\/svg\+xml/)));
    expect(drawing.asked[0]).toMatchObject({ text: FLOW, width: 400 });
    expect(document.querySelector("pre")).toBeNull();
  });

  it("stands as text while it is written, and is drawn when its last line is there", async () => {
    will(drawn());
    const answer = (text: string) => (
      <MemoryRouter>
        <Answer sessionId="hz-1" messageId="" text={text} state="writing" />
      </MemoryRouter>
    );
    const { rerender } = render(answer(`Look:\n\n\`\`\`mermaid\n${FLOW}`));
    await act(async () => {});
    expect(drawing.asked).toEqual([]);
    expect(document.querySelector("pre")).toHaveTextContent("A --> B");
    rerender(answer(`Look:\n\n${block()}\n\nAnd`));
    await waitFor(() => expect(picture()).not.toBeNull());
  });

  it("stays text in an answer that was cut off in the middle of it", async () => {
    show(<Prose state="cut">{`\`\`\`mermaid\n${FLOW}`}</Prose>);
    await act(async () => {});
    expect(drawing.asked).toEqual([]);
    expect(document.querySelector("figcaption")).toBeNull();
  });

  it("is heard by its own words, else by its text", async () => {
    will(drawn({ title: "How it goes", about: "From A to B" }));
    const { container, unmount } = show(<Prose>{block()}</Prose>);
    const [press] = await screen.findAllByRole("button", { name: "Enlarge: How it goes" });
    expect(press).toHaveAccessibleDescription("From A to B");
    await expectAccessible(container);
    unmount();
    will(drawn());
    show(<Prose>{block()}</Prose>);
    const [bare] = await screen.findAllByRole("button", { name: "Enlarge: Diagram" });
    expect(bare).toHaveAccessibleDescription("flowchart TD A --> B");
  });

  it("shows its text and why when it is wrong, and its Heinzel can be asked to mend it", async () => {
    will({ why: "wrong", line: 2, said: "Unclosed node label" });
    const { container } = show(<Answer sessionId="hz-1" messageId="m1" text={block()} />);
    expect(await screen.findByText("This diagram can't be drawn. Line 2: Unclosed node label")).toBeVisible();
    expect(document.querySelector("pre")).toHaveTextContent("A --> B");
    await userEvent.click(screen.getByRole("button", { name: "Ask for a repair" }));
    expect(prefill).toHaveBeenCalledWith(
      "hz-1",
      "Your diagram can't be drawn. Line 2: Unclosed node label Write it again so that it can.",
    );
    await expectAccessible(container);
  });

  it("offers no repair where no Heinzel can be asked", async () => {
    will({ why: "much" });
    show(<Prose>{block()}</Prose>);
    expect(await screen.findByText(/too large to draw/)).toBeVisible();
    expect(screen.queryByRole("button", { name: "Ask for a repair" })).toBeNull();
  });

  it("can be read as text and drawn again", async () => {
    will(drawn());
    show(<Prose>{block()}</Prose>);
    await userEvent.click(await screen.findByRole("button", { name: "Show the text" }));
    expect(document.querySelector("pre")).toHaveTextContent("A --> B");
    await userEvent.click(screen.getByRole("button", { name: "Show the drawing" }));
    expect(picture()).not.toBeNull();
  });

  it("opens large, copies its text, saves itself on its ground and gives the focus back", async () => {
    const user = userEvent.setup();
    will(drawn({ title: "How it goes" }));
    show(<Prose>{block()}</Prose>);
    const [press] = await screen.findAllByRole("button", { name: "Enlarge: How it goes" });
    await user.click(press as HTMLElement);
    const dialog = within(screen.getByRole("dialog", { name: "How it goes" }));
    await user.click(dialog.getByRole("button", { name: "Copy the text" }));
    expect(await navigator.clipboard.readText()).toBe(FLOW);
    await user.click(dialog.getByRole("button", { name: "Save as SVG" }));
    const file = vi.mocked(keepFile).mock.calls[0]?.[0] as File;
    expect(file.name).toBe("How-it-goes.svg");
    expect(file.size).toBeGreaterThan(SVG.length); // the ground is behind it
    await user.click(dialog.getByRole("button", { name: "Close" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(press).toHaveFocus();
  });
});
