// The left column folds in a narrow window and comes back in a wide one; only what the person does is remembered.
import { act, fireEvent, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { doctor, noTeam, shell } from "@/test/fixtures";
import { mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";

const answers = { ...shell, "/api/system/doctor": doctor, "/api/team/show": noTeam, "/api/system/daemon/jobs": [] };
const first = window.innerWidth;
const set = (width: number) => Object.defineProperty(window, "innerWidth", { configurable: true, value: width });
const resize = (width: number) =>
  act(() => {
    set(width);
    window.dispatchEvent(new Event("resize"));
  });
const open = () => screen.queryByRole("button", { name: "Collapse navigation" }) !== null;
const press = (name: string) => userEvent.setup().click(screen.getByRole("button", { name }));

beforeAll(() => {
  HTMLElement.prototype.setPointerCapture = vi.fn();
  HTMLElement.prototype.releasePointerCapture = vi.fn();
  HTMLElement.prototype.hasPointerCapture = () => false;
});
beforeEach(() => {
  localStorage.clear();
  mockApi(answers);
});
afterEach(() => {
  set(first);
  localStorage.clear();
});

describe("the left column in a window that changes its width", () => {
  it("folds when the window gets narrow, comes back when it is wide, and stores neither", () => {
    set(1440);
    renderAt("/doctor");
    expect(open()).toBe(true);
    resize(900);
    expect(open()).toBe(false);
    expect(localStorage.getItem("hz.nav.open")).toBeNull();
    resize(1440);
    expect(open()).toBe(true);
    expect(localStorage.getItem("hz.nav.open")).toBeNull();
  });

  it("stays folded in a wide window once the person folded it, also after a reload", async () => {
    set(1440);
    const { unmount } = renderAt("/doctor");
    await press("Collapse navigation");
    resize(900);
    resize(1440);
    expect(open()).toBe(false);
    unmount();
    renderAt("/doctor");
    expect(open()).toBe(false);
    await press("Expand navigation");
    expect(open()).toBe(true);
  });

  it("opens in a wide window though an earlier version had stored the window's own fold like a choice", async () => {
    localStorage.setItem("hz.nav.open", "false");
    set(1440);
    const { unmount } = renderAt("/doctor");
    expect(open()).toBe(true);
    // Folded by the person it stays folded, and an earlier version reads it as folded too.
    await press("Collapse navigation");
    expect(["true", "false", null]).not.toContain(localStorage.getItem("hz.nav.open"));
    unmount();
    renderAt("/doctor");
    expect(open()).toBe(false);
  });

  it("starts folded in a narrow window, whatever was chosen in a wide one, and opens when it gets wide", () => {
    localStorage.setItem("hz.nav.open", "true");
    set(900);
    renderAt("/doctor");
    expect(open()).toBe(false);
    resize(1440);
    expect(open()).toBe(true);
    expect(localStorage.getItem("hz.nav.open")).toBe("true");
  });

  it("stays open in a narrow window the person opened it in, over a reload, until the window gets narrower", async () => {
    set(900);
    const { unmount } = renderAt("/doctor");
    await press("Expand navigation");
    unmount();
    renderAt("/doctor");
    expect(open()).toBe(true);
    // A phone's toolbars fire resize at the same width.
    resize(900);
    expect(open()).toBe(true);
    resize(800);
    expect(open()).toBe(false);
    resize(1440);
    expect(open()).toBe(true);
  });
});

describe("the left column's edge", () => {
  const edge = () => screen.queryByRole("separator", { name: "Resize navigation" });
  const width = () => screen.getByTestId("app-shell").style.getPropertyValue("--nav-expanded-width");

  it("is pulled with the pointer or the keys, remembered, and brought back by a double click", async () => {
    set(1600);
    const user = userEvent.setup();
    const { unmount } = renderAt("/doctor");
    expect(width()).toBe("256px");
    const handle = edge() as HTMLElement;
    fireEvent.pointerDown(handle, { pointerId: 1, pointerType: "mouse", clientX: 256, button: 0 });
    handle.hasPointerCapture = () => true;
    fireEvent.pointerMove(handle, { pointerId: 1, clientX: 356 });
    fireEvent.pointerUp(handle, { pointerId: 1, clientX: 356 });
    expect(width()).toBe("356px");
    unmount();
    renderAt("/doctor");
    expect(width()).toBe("356px");
    (edge() as HTMLElement).focus();
    await user.keyboard("{ArrowRight}");
    expect(width()).toBe("372px");
    await user.keyboard("{Home}");
    expect(width()).toBe("232px");
    await user.dblClick(edge() as HTMLElement);
    expect(width()).toBe("256px");
  });

  it("has nothing to pull while the column is folded", async () => {
    set(1600);
    renderAt("/doctor");
    await press("Collapse navigation");
    expect(edge()).toBeNull();
  });
});
