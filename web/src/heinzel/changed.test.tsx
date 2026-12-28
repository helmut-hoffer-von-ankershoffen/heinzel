// A Heinzel that changed is seen as it is now at every place that shows it, whatever changed it: the page's figure, the
// chat's head, the faces beside its answers, the card that was pressed and the footer.
import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import { BLUE, changingHeinzel, RED } from "@/test/changingHeinzel";
import { posted, sessionId } from "@/test/heinzelPage";
import { mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";

afterEach(() => {
  sessionStorage.clear();
  localStorage.clear();
  vi.unstubAllGlobals();
});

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
async function open(hz: ReturnType<typeof changingHeinzel>) {
  const { calls } = mockApi(hz.answers);
  const view = renderAt(`/heinzel/${sessionId}?chat=${sessionId}`);
  await waitFor(() => expect(seen()).toEqual(everywhere("red")));
  return { ...view, calls };
}
const press = async (name: string | RegExp, within_: HTMLElement = document.body) =>
  userEvent.click(await within(within_).findByRole("button", { name }));

it("shows the new look at every place as soon as its card was pressed, and the old one again after Undo", async () => {
  const hz = changingHeinzel();
  hz.ask({ look: BLUE, looks: "a blue hat" });
  await open(hz);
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
  await open(hz);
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
  await open(hz);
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
  await open(hz);
  await press(/^Do it|^Yes|^File/, screen.getByRole("complementary", { name: "Chat" }));
  await waitFor(() => expect(seen()).toEqual(everywhere("blue")));
});

it("shows a look picked on its page in the chat and the footer, and takes it back everywhere", async () => {
  const hz = changingHeinzel();
  const { calls } = await open(hz);
  const main = within(screen.getByRole("main"));
  await userEvent.click(main.getByRole("button", { name: "Change the look" }));
  await userEvent.click(await main.findByRole("radio", { name: "Blue" }));
  await waitFor(() => expect(seen()).toEqual(everywhere("blue")));
  expect(posted(calls, "/heinzel/profile")).toHaveLength(1);
  await userEvent.click(await main.findByRole("button", { name: "Undo" }));
  await waitFor(() => expect(seen()).toEqual(everywhere("red")));
});

it("offers no Undo on its page that would take away what was changed after it", async () => {
  const hz = changingHeinzel();
  await open(hz);
  const main = within(screen.getByRole("main"));
  await userEvent.click(main.getByRole("button", { name: "Change the look" }));
  await userEvent.click(await main.findByRole("radio", { name: "Blue" }));
  expect(await main.findByRole("button", { name: "Undo" })).toBeInTheDocument();
  hz.change({ name: "Fritz" });
  act(() => void window.dispatchEvent(new Event("focus")));
  expect(await main.findByRole("heading", { level: 1, name: "Fritz" })).toBeInTheDocument();
  expect(main.queryByRole("button", { name: "Undo" })).toBeNull();
  await userEvent.click(await main.findByRole("radio", { name: "Purple" }));
  await waitFor(() => expect(seen()).toEqual(everywhere("purple")));
  await userEvent.click(await main.findByRole("button", { name: "Undo" }));
  await waitFor(() => expect(seen()).toEqual(everywhere("blue")));
  expect(main.getByRole("heading", { level: 1, name: "Fritz" })).toBeInTheDocument();
});

it("shows what was changed elsewhere with the next read of the list, once and not in circles", async () => {
  const hz = changingHeinzel();
  const { client, calls } = await open(hz);
  const reads = () => calls.filter((one) => new URL(one.url).pathname === "/api/heinzel/session").length;
  const before = reads();
  hz.change({ appearance: BLUE, name: "Fritz" }); // the CLI, the phone, another Heinzel
  await act(() => client.refetchQueries({ queryKey: ["heinzel", "sessions"] })); // as its clock and the focus do
  await waitFor(() => expect(seen()).toEqual(everywhere("blue")));
  expect(await screen.findByRole("textbox", { name: "Message Fritz" })).toBeInTheDocument();
  await act(() => new Promise((done) => setTimeout(done, 200)));
  expect(reads() - before).toBeLessThanOrEqual(2); // the page follows its turns as well
});

it("reads the list again when the person turns to the window", async () => {
  const hz = changingHeinzel();
  await open(hz);
  hz.change({ appearance: BLUE });
  act(() => void window.dispatchEvent(new Event("focus")));
  await waitFor(() => expect(seen()).toEqual(everywhere("blue")));
});

it("hears of a change in another window of this browser", async () => {
  const hz = changingHeinzel();
  await open(hz);
  const other = new BroadcastChannel("hz.heinzel");
  hz.change({ appearance: BLUE });
  other.postMessage({ ids: [sessionId] });
  await waitFor(() => expect(seen()).toEqual(everywhere("blue")));
  other.close();
});

it("shows at both places that it was retired, and that it is back", async () => {
  const hz = changingHeinzel();
  await open(hz);
  await press(/^Retire Helmi, and keep/);
  await press("Retire Helmi", screen.getByRole("main"));
  await press("Retire Helmi", await screen.findByRole("alertdialog", { name: "Retire Helmi?" }));
  expect(await screen.findByText("Retired · Bring it back on its page")).toBeInTheDocument();
  await press("Bring Helmi back");
  await press("Bring Helmi back", await screen.findByRole("alertdialog", { name: "Bring Helmi back?" }));
  expect(await screen.findByRole("textbox", { name: "Message Helmi" })).toBeInTheDocument();
});
