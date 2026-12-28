// A Heinzel that changed is seen as it is now at every place that shows it, whatever changed it: the page's figure, the
// chat's head, the faces beside its answers, the card that was pressed and the footer.
import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { BLUE, changingHeinzel, RED } from "@/test/changingHeinzel";
import { posted, sessionId } from "@/test/heinzelPage";
import { mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";

afterEach(() => {
  sessionStorage.clear();
  localStorage.clear();
  vi.unstubAllGlobals();
});

type Hz = ReturnType<typeof changingHeinzel>;
const figure = (selector: string) => document.querySelector(`${selector} svg[data-view]`);
const PLACES = {
  page: "main header",
  head: ".chat-panel-header",
  answer: "[data-message-speaker=heinzel]",
  footer: "footer",
};
/** One part of the figure at each place, for one look at all of them. */
const seen = (part: "hat" | "shirt" | "beard" = "hat") =>
  Object.fromEntries(Object.entries(PLACES).map(([place, at]) => [place, figure(at)?.getAttribute(`data-${part}`)]));
const everywhere = (now: string) => Object.fromEntries(Object.keys(PLACES).map((place) => [place, now]));
const card = () => figure("[data-outcome]")?.getAttribute("data-hat");

/** Its page with its chat beside it, once every place shows it as it begins. */
async function open(hz: Hz, tells = true) {
  const { calls } = mockApi(hz.answers, tells ? hz.number : undefined);
  const view = renderAt(`/heinzel/${sessionId}?chat=${sessionId}`);
  await waitFor(() => expect(seen()).toEqual(everywhere("red")));
  return { ...view, calls };
}
const press = async (name: string | RegExp, within_: HTMLElement = document.body) =>
  userEvent.click(await within(within_).findByRole("button", { name }));

describe.each([
  ["an hz that tells what changed", true],
  ["an hz from before, which only answers", false],
])("with %s", (_name, tells) => {
  /** The CLI, the phone, another Heinzel changed it: hz says so, or another window of this browser does. */
  const elsewhere = (hz: Hz) => {
    if (tells) return act(() => hz.stream());
    const other = new BroadcastChannel("hz.heinzel");
    other.postMessage({ ids: [sessionId] });
    other.close();
  };

  it("shows the new look at every place as soon as its card was pressed, and the old one again after Undo", async () => {
    const hz = changingHeinzel();
    hz.ask({ look: BLUE, looks: "a blue hat" });
    await open(hz, tells);
    await press("Change Helmi");
    await waitFor(() => expect(seen()).toEqual(everywhere("blue")));
    expect(card()).toBe("blue");
    await press("Undo: Another look");
    await waitFor(() => expect(seen()).toEqual(everywhere("red")));
    expect(card()).toBe("red");
  });

  it("shows a new name of a card in the chat, on the page and on the card itself, and the old one after Undo", async () => {
    const hz = changingHeinzel();
    hz.ask({ name: "Fritz" });
    await open(hz, tells);
    await press("Change Helmi");
    expect(await screen.findByRole("heading", { level: 1, name: "Fritz" })).toBeInTheDocument();
    expect(await screen.findByRole("textbox", { name: "Message Fritz" })).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: "Open Fritz" })).toBeInTheDocument();
    await press("Undo: Another look");
    expect(await screen.findByRole("heading", { level: 1, name: "Helmi" })).toBeInTheDocument();
    expect(await screen.findByRole("textbox", { name: "Message Helmi" })).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: "Open Helmi" })).toBeInTheDocument();
  });

  it("shows what a talk changed as soon as its answer is there", async () => {
    const hz = changingHeinzel();
    await open(hz, tells);
    hz.willChange({ appearance: { ...RED, hat: "green", shirt: "purple", beard: "long" } });
    await userEvent.type(screen.getByRole("textbox", { name: "Message Helmi" }), "Wear a green hat{Enter}");
    expect(await screen.findByText("Done.")).toBeInTheDocument();
    await waitFor(() => expect(seen()).toEqual(everywhere("green")));
    expect(seen("shirt")).toEqual(everywhere("purple"));
    expect(seen("beard")).toEqual(everywhere("long"));
  });

  it("shows what a yes to a card of the chat changed", async () => {
    const hz = changingHeinzel();
    hz.card({ appearance: BLUE });
    await open(hz, tells);
    await press(/^Do it|^Yes|^File/, screen.getByRole("complementary", { name: "Chat" }));
    await waitFor(() => expect(seen()).toEqual(everywhere("blue")));
  });

  it("shows a look picked on its page in the chat and the footer, and takes it back everywhere", async () => {
    const hz = changingHeinzel();
    const { calls } = await open(hz, tells);
    const main = within(screen.getByRole("main"));
    await userEvent.click(main.getByRole("button", { name: "Change the look" }));
    await userEvent.click(await main.findByRole("radio", { name: "Blue" }));
    await waitFor(() => expect(seen()).toEqual(everywhere("blue")));
    expect(posted(calls, "/heinzel/profile")).toHaveLength(1);
    await userEvent.click(await main.findByRole("button", { name: "Undo" }));
    await waitFor(() => expect(seen()).toEqual(everywhere("red")));
  });

  it("takes back only what was pressed on its page, and offers no Undo once that was changed again", async () => {
    const hz = changingHeinzel();
    await open(hz, tells);
    const main = within(screen.getByRole("main"));
    await userEvent.click(main.getByRole("button", { name: "Change the look" }));
    await userEvent.click(await main.findByRole("radio", { name: "Blue" }));
    expect(await main.findByRole("button", { name: "Undo" })).toBeInTheDocument();
    hz.change({ name: "Fritz" });
    elsewhere(hz);
    expect(await main.findByRole("heading", { level: 1, name: "Fritz" })).toBeInTheDocument();
    await userEvent.click(main.getByRole("button", { name: "Undo" }));
    await waitFor(() => expect(seen()).toEqual(everywhere("red")));
    expect(main.getByRole("heading", { level: 1, name: "Fritz" })).toBeInTheDocument();
    await userEvent.click(await main.findByRole("radio", { name: "Purple" }));
    expect(await main.findByRole("button", { name: "Undo" })).toBeInTheDocument();
    await waitFor(() => expect(seen()).toEqual(everywhere("purple")));
    hz.change({ appearance: { ...RED, hat: "green" } });
    elsewhere(hz);
    await waitFor(() => expect(seen()).toEqual(everywhere("green")));
    expect(main.queryByRole("button", { name: "Undo" })).toBeNull();
  });

  it("shows at both places that it was retired, and that it is back", async () => {
    const hz = changingHeinzel();
    await open(hz, tells);
    await press(/^Retire Helmi, and keep/);
    await press("Retire Helmi", screen.getByRole("main"));
    await press("Retire Helmi", await screen.findByRole("alertdialog", { name: "Retire Helmi?" }));
    expect(await screen.findByText("Retired · Bring it back on its page")).toBeInTheDocument();
    await press("Bring Helmi back");
    await press("Bring Helmi back", await screen.findByRole("alertdialog", { name: "Bring Helmi back?" }));
    expect(await screen.findByRole("textbox", { name: "Message Helmi" })).toBeInTheDocument();
  });

  it("shows at every place what was changed elsewhere", async () => {
    const hz = changingHeinzel();
    await open(hz, tells);
    hz.change({ appearance: BLUE, name: "Fritz" });
    elsewhere(hz);
    await waitFor(() => expect(seen()).toEqual(everywhere("blue")));
    expect(await screen.findByRole("textbox", { name: "Message Fritz" })).toBeInTheDocument();
  });
});

/** How often its own answer and the list were asked for. */
const reads = (calls: Request[]) =>
  calls.filter((one) => ["/api/heinzel/session", "/api/heinzel/sessions"].includes(new URL(one.url).pathname)).length;
const soon = (ms = 200) => act(() => new Promise((done) => setTimeout(done, ms)));

it("draws what was changed elsewhere from the news alone, in one go and without a read of it", async () => {
  const hz = changingHeinzel();
  const { calls } = await open(hz);
  await soon();
  const before = reads(calls);
  hz.change({ appearance: BLUE, name: "Fritz" });
  act(() => hz.stream());
  await waitFor(() => expect(seen()).toEqual(everywhere("blue")), { timeout: 200 });
  expect(screen.getByRole("textbox", { name: "Message Fritz" })).toBeInTheDocument();
  await soon();
  expect(reads(calls)).toBe(before);
});

it("asks little of hz after a press, and nothing twice", async () => {
  const hz = changingHeinzel();
  hz.ask({ look: BLUE, looks: "a blue hat" });
  const { calls } = await open(hz);
  hz.does("idle");
  act(() => hz.stream()); // the stream is there
  await soon();
  const before = calls.length;
  const number = hz.number();
  await press("Change Helmi");
  await waitFor(() => expect(hz.number()).toBeGreaterThan(number));
  act(() => hz.stream());
  await waitFor(() => expect(seen()).toEqual(everywhere("blue")));
  await soon(600);
  const after = calls.slice(before).map((one) => one.url);
  expect(after.length, after.join(" ")).toBeLessThanOrEqual(7); // the press itself, and six reads
  expect(after).toHaveLength(new Set(after).size);
});

it("says that it works, and stops saying so, with the news alone", async () => {
  // Asked from another device, the chat's head said "Works on a job" until the next round of the list.
  const hz = changingHeinzel();
  await open(hz);
  const head = () => document.querySelector(".chat-panel-header [data-activity]")?.getAttribute("data-activity");
  hz.does("working");
  act(() => hz.stream());
  await waitFor(() => expect(head()).toBe("working"));
  hz.does("idle");
  act(() => hz.stream());
  await waitFor(() => expect(head()).toBe("idle"));
});

it("finds out by itself when it has missed something, from any answer that knows more", async () => {
  const hz = changingHeinzel();
  const { client } = await open(hz);
  hz.change({ appearance: BLUE }); // and the stream is dead
  await act(() => client.refetchQueries({ queryKey: ["heinzel", "jobs"] }));
  await waitFor(() => expect(seen()).toEqual(everywhere("blue")), { timeout: 3_000 });
});
