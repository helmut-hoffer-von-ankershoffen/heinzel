// A screenshot for the next message: who takes it here, the line and the key for it, and where the picture lands. The
// browser's chooser and the app are stand-ins; no test takes a picture of a screen.
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useRef, useState } from "react";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { Providers, queryClient } from "@/app/providers";
import { expectAccessible, mockApi } from "@/test/render";
import { ChatField } from "./ChatField";
import { hasCamera, screenshotBy } from "./device";
import { takeScreenshot } from "./screenshot";
import { forgetThings, tilesOf, useThings } from "./things";

let chat = "";
let count = 0;
const adding = {
  ...{ pictures: true, pictures_why: "", folders: true, folders_why: "", most_bytes: 20_000_000, most_files: 10 },
  ...{ accept: ["image/*"], endings: [".png"], goes_to: "Claude", machine: "Mac mini" },
};
const places = { places: [], hidden: [], machine: "Mac mini", here: false };

function Field() {
  const things = useThings(chat);
  const input = useRef<HTMLTextAreaElement>(null);
  const [text, setText] = useState("");
  return (
    <div data-chat="">
      <ChatField
        {...{ sessionId: chat, name: "Pip", things, input, id: "field", label: "Message Pip", value: text }}
        {...{ maxLength: 4000, placeholder: "Message Pip", disabled: false, onValue: setText, onKeyDown: () => {} }}
        signs={[]}
        onSigns={() => {}}
        send={{ label: "Send", disabled: !things.ready || (!text && !things.any) }}
      />
    </div>
  );
}
const shown = (pictures = true) => {
  const api = mockApi({
    "/api/heinzel/adding": { ...adding, pictures, pictures_why: pictures ? "" : "No pictures here." },
    "/api/heinzel/tool-places": places,
  });
  const drawn = render(
    <Providers client={queryClient()}>
      <MemoryRouter>
        <Field />
      </MemoryRouter>
    </Providers>,
  );
  return { ...api, ...drawn };
};
const openMenu = async () => {
  await userEvent.click(screen.getByRole("button", { name: "Add files, photos or connectors" }));
  return within(await screen.findByRole("menu")).getAllByRole("menuitem");
};
const app = (...answers: object[]) => {
  const screenshot = vi.fn(async (_way: string) => answers.shift() ?? null);
  vi.stubGlobal("heinzelDesktop", { clientFlavor: "native", addFiles: true, screenshot });
  return screenshot;
};
const taken = { state: "taken", picture: btoa("made up"), type: "image/png" };

beforeEach(() => {
  count += 1;
  chat = `hz-shot-${count}`;
  forgetThings();
});
afterEach(() => {
  Reflect.deleteProperty(navigator, "mediaDevices");
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

it("stands at the top of the menu, and the app's picture hangs at the message, not sent", async () => {
  const screenshot = app(taken);
  const { calls } = shown();
  const [first] = await openMenu();
  expect(first).toHaveTextContent(/^ScreenshotCtrl Shift S$/);
  await userEvent.click(first as HTMLElement);
  expect(await screen.findByText("Screenshot.png")).toBeInTheDocument();
  expect(screenshot).toHaveBeenCalledExactlyOnceWith("area");
  expect(tilesOf(chat)).toHaveLength(1);
  expect(tilesOf(chat)[0]?.kind).toBe("picture");
  expect(calls.some((call) => call.url.includes("/chat"))).toBe(false);
  expect(screen.getByRole("textbox")).toHaveFocus();
});

it("has a key of its own, also while the focus is nowhere, and Escape leaves the message as it was", async () => {
  const screenshot = app({ state: "given-up" }, taken);
  shown();
  await userEvent.keyboard("{Control>}{Shift>}S{/Shift}{/Control}");
  await waitFor(() => expect(screenshot).toHaveBeenCalledTimes(1));
  await waitFor(() => expect(screen.getByRole("textbox")).toHaveFocus());
  expect(tilesOf(chat)).toHaveLength(0);
  await userEvent.keyboard("{Control>}{Shift>}S{/Shift}{/Control}");
  await waitFor(() => expect(tilesOf(chat)).toHaveLength(1));
  expect(screen.getByRole("textbox")).toHaveValue("");
});

it("offers a window when macOS lets the app see no screen, and says how to allow areas", async () => {
  const screenshot = app({ state: "not-allowed" }, taken);
  const { container } = shown();
  await userEvent.click((await openMenu())[0] as HTMLElement);
  const help = await screen.findByRole("dialog", { name: "Screenshot" });
  expect(help).toHaveTextContent("Screen & System Audio Recording, then open the app again.");
  await expectAccessible(container);
  await userEvent.click(within(help).getByRole("button", { name: "Choose a window" }));
  await waitFor(() => expect(tilesOf(chat)).toHaveLength(1));
  expect(screenshot.mock.calls).toEqual([["area"], ["window"]]);
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
});

it("says on a tile that it did not work", async () => {
  app({ state: "failed" });
  shown();
  await userEvent.click((await openMenu())[0] as HTMLElement);
  const row = await screen.findByRole("list", { name: "Goes with your message" });
  expect(row).toHaveTextContent("The screenshot didn’t work. Try it again.");
});

it("is not there where the AI takes no pictures", async () => {
  app(taken);
  shown(false);
  expect((await openMenu()).map((item) => item.textContent)).not.toContain("ScreenshotCtrl Shift S");
});

const browser = (getDisplayMedia: unknown) =>
  Object.defineProperty(navigator, "mediaDevices", {
    configurable: true,
    value: { getDisplayMedia, enumerateDevices: async () => [] },
  });

it("takes one picture in a browser and ends the sharing at once", async () => {
  const stop = vi.fn();
  const getDisplayMedia = vi.fn(async (_wish: object) => ({ getTracks: () => [{ stop }] }));
  browser(getDisplayMedia);
  vi.spyOn(HTMLMediaElement.prototype, "play").mockImplementation(async function (this: HTMLMediaElement) {
    this.onloadeddata?.(new Event("loadeddata"));
  });
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(null);
  vi.spyOn(HTMLCanvasElement.prototype, "toBlob").mockImplementation((done) => done(new Blob(["x"])));
  shown();
  await userEvent.click((await openMenu())[0] as HTMLElement);
  expect(await screen.findByText("Screenshot.png")).toBeInTheDocument();
  expect(getDisplayMedia).toHaveBeenCalledOnce();
  expect(getDisplayMedia.mock.calls[0]?.[0]).toMatchObject({ audio: false });
  expect(stop).toHaveBeenCalledOnce();
});

it.each(["play", "toBlob"])("ends the sharing when %s never answers, and the next press works", async (stuck) => {
  vi.useFakeTimers();
  try {
    const stop = vi.fn();
    const getDisplayMedia = vi.fn(async () => ({ getTracks: () => [{ stop }] }));
    browser(getDisplayMedia);
    vi.spyOn(HTMLMediaElement.prototype, "play").mockImplementation(function (this: HTMLMediaElement) {
      this.onloadeddata?.(new Event("loadeddata"));
      return stuck === "play" ? new Promise(() => {}) : Promise.resolve();
    });
    vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(null);
    vi.spyOn(HTMLCanvasElement.prototype, "toBlob").mockImplementation(() => {});
    for (const times of [1, 2]) {
      const shot = takeScreenshot("area", false);
      await vi.advanceTimersByTimeAsync(5000);
      expect(await shot).toEqual({ why: "The screenshot didn’t work. Try it again." });
      expect(getDisplayMedia).toHaveBeenCalledTimes(times);
      expect(stop).toHaveBeenCalledTimes(times);
    }
  } finally {
    vi.useRealTimers();
  }
});

it("tells giving up from a browser that may not see the screen", async () => {
  const refusals = ["Permission denied", "Permission denied by system"];
  browser(async () => {
    throw new DOMException(refusals.shift(), "NotAllowedError");
  });
  shown();
  await userEvent.click((await openMenu())[0] as HTMLElement);
  await waitFor(() => expect(refusals).toHaveLength(1));
  await waitFor(() => expect(screen.getByRole("textbox")).toHaveFocus());
  expect(tilesOf(chat)).toHaveLength(0);
  await userEvent.click((await openMenu())[0] as HTMLElement);
  const row = await screen.findByRole("list", { name: "Goes with your message" });
  expect(row).toHaveTextContent("This browser may not see your screen.");
});

it("is nobody's work in an older app, in the Electron app and in a phone's browser", () => {
  const getDisplayMedia = async () => null;
  vi.stubGlobal("heinzelDesktop", { clientFlavor: "native", addFiles: true });
  browser(getDisplayMedia);
  expect(screenshotBy()).toBeNull();
  vi.stubGlobal("heinzelDesktop", { clientFlavor: "electron" });
  expect(screenshotBy()).toBeNull();
  vi.stubGlobal("heinzelDesktop", undefined);
  expect(screenshotBy()).toBe("browser");
  browser(undefined);
  expect(screenshotBy()).toBeNull();
});

it.each([
  ["phone", undefined, "application/octet-stream", "Add files"],
  ["phone", true, "image/*,application/octet-stream", "Add files or photos"],
  ["mac", undefined, "", "Add files or photos"],
  ["mac", true, "", "Add files or photos"],
])("an app on a %s that says camera: %s never offers one it can't open", async (where, camera, accept, line) => {
  if (where === "phone")
    vi.spyOn(navigator, "userAgent", "get").mockReturnValue("Mozilla/5.0 (iPhone; CPU iPhone OS 27_0)");
  const devices = { getUserMedia: async () => null, enumerateDevices: async () => [{ kind: "videoinput" }] };
  Object.defineProperty(navigator, "mediaDevices", { configurable: true, value: devices });
  vi.stubGlobal("heinzelDesktop", { clientFlavor: "native", addFiles: true, ...(camera && { camera }) });
  const { container } = shown();
  // An image type brings the system's own menu there, whose camera would end an app that declares none.
  expect(container.querySelector('input[type="file"][multiple]')?.getAttribute("accept") ?? "").toBe(accept);
  expect(await hasCamera()).toBe(camera === true);
  const lines = (await openMenu()).map((each) => each.textContent?.replace("Ctrl U", ""));
  expect(lines).toContain(line);
  expect(lines.includes("Take a photo")).toBe(camera === true);
  expect(screen.queryByText(/In Safari it works/) !== null).toBe(where === "phone" && !camera);
});

const cameraApp = (getUserMedia: unknown) => {
  const enumerateDevices = async () => [{ kind: "videoinput" }];
  Object.defineProperty(navigator, "mediaDevices", { configurable: true, value: { getUserMedia, enumerateDevices } });
  vi.stubGlobal("heinzelDesktop", { clientFlavor: "native", addFiles: true, camera: true });
};

it("opens the camera in the Mac app only on a press, and says it when the person refused", async () => {
  const getUserMedia = vi.fn(async (_wish: object) => {
    throw new DOMException("refused", "NotAllowedError");
  });
  cameraApp(getUserMedia);
  shown();
  await openMenu();
  expect(getUserMedia).not.toHaveBeenCalled();
  await userEvent.click(screen.getByRole("menuitem", { name: "Take a photo" }));
  const sheet = await screen.findByRole("dialog", { name: "Take a photo" });
  expect(await within(sheet).findByRole("alert")).toHaveTextContent("The camera is not allowed here.");
  // The app asks for the camera alone: with the microphone it refuses.
  expect(getUserMedia.mock.calls).toEqual([[{ video: expect.anything() }]]);
  await userEvent.click(within(sheet).getByRole("button", { name: "Close" }));
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  expect(screen.getByRole("button", { name: "Add files, photos or connectors" })).toHaveFocus();
});

it("opens the phone's own camera in an app that says it has one", async () => {
  vi.spyOn(navigator, "userAgent", "get").mockReturnValue("Mozilla/5.0 (iPhone; CPU iPhone OS 27_0)");
  const getUserMedia = vi.fn();
  cameraApp(getUserMedia);
  const { container } = shown();
  await openMenu();
  const field = container.querySelector<HTMLInputElement>('input[type="file"][capture]') as HTMLInputElement;
  const opened = vi.spyOn(field, "click").mockImplementation(() => {});
  await userEvent.click(screen.getByRole("menuitem", { name: "Take a photo" }));
  expect(opened).toHaveBeenCalledOnce();
  expect(field).toHaveAttribute("accept", "image/*");
  expect(getUserMedia).not.toHaveBeenCalled();
});
