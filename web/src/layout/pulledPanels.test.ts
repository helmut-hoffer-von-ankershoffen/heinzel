import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { hand, sized } from "@/test/pulled";
import { pullChat, pullColumn, pullPanel } from "./pulledPanels";

let { pull } = hand();
const find = (selector: string) => document.querySelector(selector) as HTMLElement;

beforeEach(() => {
  ({ pull } = hand());
  vi.stubGlobal("matchMedia", () => ({ matches: true }));
  document.body.innerHTML = `<div id="scroller"><div id="panel"><div class="workspace-tabs"><button>Chat</button></div>
    <aside><div class="chat-panel-header"><button><b>Pip</b></button></div><p>Words</p></aside></div></div>`;
});
afterEach(() => vi.unstubAllGlobals());

describe("the chat's top row beside the page", () => {
  it("takes the chat away to the right after a third of its width, not by its words", () => {
    const close = vi.fn();
    sized(find("#panel"), { offsetWidth: 420 });
    const stop = pullChat(find("#panel"), close);
    const shift = () => find("aside").style.transform;
    pull(find("b"), 100, 0, { held: () => expect(shift()).toBe("translateX(100px)") });
    expect(shift()).toBe("");
    pull(find("b"), -300, 0, { held: () => expect(shift()).toBe("translateX(0px)") });
    pull(find("p"), 300, 0, { held: () => expect(shift()).toBe("") });
    expect(close).not.toHaveBeenCalled();
    pull(find("b"), 160, 0);
    expect(close).toHaveBeenCalledOnce();
    stop();
  });
});

describe("the panel's top rows below the page", () => {
  const setUp = (active: string) => {
    const [scroller, panel] = [find("#scroller"), find("#panel")];
    sized(scroller, { clientHeight: 600, scrollHeight: 2000 });
    sized(panel, { offsetTop: 1400 });
    panel.dataset.active = active;
    scroller.scrollTo = ((to: ScrollToOptions) => {
      scroller.scrollTop = to.top ?? 0;
    }) as typeof scroller.scrollTo;
    const choose = vi.fn((wanted: boolean) => {
      panel.dataset.active = wanted ? "chat" : "page";
    });
    const stop = pullPanel(panel, scroller, choose);
    return { scroller, choose, stop };
  };

  it("bring it down until the page is all there is, and it springs back after less", () => {
    const { scroller, choose, stop } = setUp("chat");
    scroller.scrollTop = 1400;
    pull(find("b"), 0, 150, { held: () => expect(scroller.scrollTop).toBe(1250) });
    expect(scroller.scrollTop).toBe(1400);
    pull(find("b"), 0, 250);
    expect(scroller.scrollTop).toBe(800);
    expect(choose).not.toHaveBeenCalled(); // while it still scrolls
    scroller.dispatchEvent(new Event("scrollend"));
    expect(choose.mock.calls).toEqual([[false]]);
    stop();
  });

  it("take a chat that has the whole screen along, down to the page and up again", () => {
    const { scroller, choose, stop } = setUp("chat");
    const panel = find("#panel");
    const shift = () => panel.style.transform;
    choose.mockImplementation((wanted: boolean) => {
      panel.dataset.active = wanted ? "chat" : "page";
      if (wanted) panel.dataset.chatAlone = "true";
      else delete panel.dataset.chatAlone;
    });
    choose(true);
    choose.mockClear();
    pull(find("b"), 0, 150, { held: () => expect(shift()).toBe("translateY(150px)") });
    expect([shift(), choose.mock.calls]).toEqual(["", []]);
    pull(find("b"), 0, 250);
    expect([shift(), choose.mock.calls]).toEqual(["", [[false]]]);
    // From the row of tabs at the foot of the page.
    panel.getBoundingClientRect = () => new DOMRect(0, 550, 390, 50);
    scroller.scrollTop = 850;
    const tabs = find(".workspace-tabs button");
    pull(tabs, 0, -100, { held: () => expect(shift()).toBe("translateY(450px)") });
    expect([shift(), choose.mock.lastCall]).toEqual(["", [false]]);
    pull(tabs, 0, -300);
    expect([shift(), choose.mock.lastCall]).toEqual(["", [true]]);
    expect(scroller.scrollTop).toBe(850);
    stop();
  });

  it("bring it up from the end of the page, where only the tabs stand", () => {
    const { scroller, choose, stop } = setUp("page");
    scroller.scrollTop = 840;
    pull(find(".workspace-tabs"), 0, -100, { held: () => expect(scroller.scrollTop).toBe(940) });
    expect(scroller.scrollTop).toBe(840);
    scroller.dispatchEvent(new Event("scrollend"));
    expect(choose.mock.calls).toEqual([[true], [false]]);
    pull(find(".workspace-tabs"), 0, -250);
    expect(scroller.scrollTop).toBe(1400);
    scroller.dispatchEvent(new Event("scrollend"));
    expect(choose).toHaveBeenLastCalledWith(true);
    stop();
  });
});

describe("the left column", () => {
  it("folds to its icons and opens again, as its button does", () => {
    const choose = vi.fn();
    const column = find("aside");
    column.style.setProperty("--nav-expanded-width", "236px");
    let stop = pullColumn(column, true, choose);
    pull(find("p"), -50, 0, { held: () => expect(column.style.width).toBe("186px") });
    expect(column.style.width).toBe("");
    expect(choose).not.toHaveBeenCalled();
    pull(find("p"), -300, 0, { held: () => expect(column.style.width).toBe("56px") });
    expect(choose).toHaveBeenLastCalledWith(false);
    stop();
    stop = pullColumn(column, false, choose);
    pull(find("p"), 80, 0, { held: () => expect(column.style.width).toBe("136px") });
    expect(choose).toHaveBeenLastCalledWith(true);
    stop();
  });
});
