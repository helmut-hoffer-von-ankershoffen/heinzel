import "@testing-library/jest-dom/vitest";
import { cleanup, configure } from "@testing-library/react";
import { afterEach, beforeEach, vi } from "vitest";
import { forgetTurns } from "@/api/readTurns";
import { forgetInside } from "@/chat/inside/place";
import { forgetNews } from "@/heinzel/news";
import { pendingSettings } from "@/layout/pendingSettings";
import { resetSignedIn } from "@/layout/signedIn";
import { noteSignIn } from "@/lib/keptDrafts";
import { resetOperationRun } from "@/lib/operationRun";
import { splash } from "@/splash/store";
import { startBudget } from "./budget";
import { skipAfterTimeout } from "./timedOut";

// The API is mocked and answers at once, so a findBy or waitFor only waits for this process's CPU. At Testing Library's
// default of 1 s a full-route render failed 4 of 6 runs at CPU stress; no test measures speed with it.
configure({ asyncUtilTimeout: 10_000 });

beforeEach((context) => {
  skipAfterTimeout(context);
  context.onTestFinished(startBudget());
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  sessionStorage.clear();
  localStorage.clear();
  delete (window as Window & { heinzelDesktop?: object }).heinzelDesktop;
  noteSignIn(true); // the page signed out in one test is not signed out in the next
  resetOperationRun();
  forgetNews(); // what this page has heard of the Heinzels, and how new its answers are
  forgetTurns(); // a read that no test answered keeps its turn no longer
  forgetInside(); // an open side panel of a chat stays from one chat to the next
  resetSignedIn(); // "Signed in to ..." stays for half a minute
  pendingSettings.reset(); // the settings that wait for a restart, kept across the Settings dialog
  splash.reset(); // the page's splash store, which the query cache, the theme and a restart report to
});

// jsdom has neither; React Flow and the theme ask for them.
class Observer {
  observe() {}
  unobserve() {}
  disconnect() {}
}
globalThis.ResizeObserver ??= Observer as unknown as typeof ResizeObserver;
window.matchMedia ??= ((query: string) => ({
  matches: false,
  media: query,
  onchange: null,
  addEventListener() {},
  removeEventListener() {},
  addListener() {},
  removeListener() {},
  dispatchEvent: () => false,
})) as unknown as typeof window.matchMedia;

// jsdom's <dialog> can't open as a modal; opening it is what the search palette needs from it.
HTMLDialogElement.prototype.showModal ??= function showModal(this: HTMLDialogElement) {
  this.open = true;
};
HTMLDialogElement.prototype.show ??= function show(this: HTMLDialogElement) {
  this.open = true;
};
HTMLDialogElement.prototype.close ??= function close(this: HTMLDialogElement) {
  this.open = false;
  this.dispatchEvent(new Event("close"));
};
