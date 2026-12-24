import { afterEach, describe, expect, it } from "vitest";
import { showInChat } from "./showInChat";

const at = (element: HTMLElement, top: number, bottom: number) => {
  element.getBoundingClientRect = () => ({ top, bottom }) as DOMRect;
};

function place(top: number, bottom: number) {
  document.body.innerHTML = "<div data-conversation><p>Opened</p></div>";
  const box = document.querySelector("div") as HTMLElement;
  const part = document.querySelector("p") as HTMLElement;
  at(box, 100, 500);
  at(part, top, bottom);
  box.scrollTop = 1000;
  showInChat(part);
  return box.scrollTop - 1000;
}

afterEach(() => {
  document.body.innerHTML = "";
});

describe("showing what opened in the conversation", () => {
  it.each([
    ["leaves what is in view alone", 200, 300, 0],
    ["moves up what ends below the edge", 450, 550, 62],
    ["shows the beginning of what is taller than the chat", 450, 1450, 338],
    ["moves down what begins above", 40, 90, -72],
  ])("%s", (_name, top, bottom, moved) => {
    expect(place(top, bottom)).toBe(moved);
  });

  it("does nothing outside a conversation", () => {
    expect(() => showInChat(document.createElement("p"))).not.toThrow();
    expect(() => showInChat(null)).not.toThrow();
  });
});
