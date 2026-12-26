// The message box on the page of the Heinzels: the first message makes one and is sent to it; later ones go to the one
// talked to last (ADR 0157, 0194).
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it } from "vitest";
import { base } from "@/test/chat";
import { mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";

const helmi = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";
const WISH = "Tell me the time every hour.";

const nameOf = (id: string) => (id === helmi ? "Helmi" : "Fritz");
const snapshot = (id: string) => ({ session_id: id, heinzel_id: id, name: nameOf(id), messages: [] });

/** A fresh hz: the list is empty until the first Heinzel is made; `answers` says how each creation goes. */
function fresh(answers: (() => object | null)[] = [], there: string[] = []) {
  const listed = [...there];
  const wanted: { request_id: string; name: string }[] = [];
  const sent: { session_id: string; request_id: string; message: string }[] = [];
  mockApi({
    ...base,
    "/api/heinzel/list": { heinzelmaennchen: [], next: [] },
    "/api/heinzel/sessions": () => ({
      sessions: listed.map((id) => ({ session_id: id, name: nameOf(id), state: "awake", last_seq: 1 })),
    }),
    "/api/heinzel/session": (request: Request) => snapshot(new URL(request.url).searchParams.get("session_id") ?? ""),
    "/api/heinzel/new-chat": async (request: Request) => {
      wanted.push(await request.clone().json());
      const refused = answers.shift()?.();
      if (refused) return refused;
      listed.push(helmi);
      return snapshot(helmi);
    },
    "/api/heinzel/chat": async (request: Request) => {
      const body = await request.clone().json();
      sent.push(body);
      return { session_id: body.session_id, request_id: body.request_id, disposition: "queued", inbox_position: 1 };
    },
  });
  return { wanted, sent };
}

beforeEach(() => {
  localStorage.clear();
  sessionStorage.clear();
});

/** hz counts what comes under the id of a link as somebody else's words (ADR 0198): this was typed here. */
const TYPED = expect.not.stringMatching(/^link-/);
const box = () => screen.findByRole("textbox", { name: /Say what you want done\.$/ });

it("makes the first Heinzel and gives it the words", async () => {
  const { wanted, sent } = fresh();
  const user = userEvent.setup();
  renderAt("/heinzel");
  expect(await screen.findByRole("button", { name: "Send" })).toBeDisabled();
  await user.type(await box(), `${WISH}{Enter}`);
  const chat = within(await screen.findByRole("complementary", { name: "Chat" }));
  expect(await chat.findByRole("textbox", { name: "Message Helmi" })).toBeInTheDocument();
  await waitFor(() => expect(sent).toHaveLength(1));
  expect(sent[0]).toMatchObject({ session_id: helmi, message: WISH, request_id: TYPED });
  expect(wanted).toHaveLength(1);
  expect(wanted[0]).toMatchObject({ name: "Helmi" });
  // From now on the box writes to it, and it is empty.
  expect(await screen.findByRole("button", { name: "Send to Helmi" })).toBeDisabled();
  expect(await box()).toHaveValue("");
  expect(localStorage.getItem("hz.chat.first-heinzel")).toBeNull();
});

it("stands in the chat on every other page, and only once on the page of the Heinzels", async () => {
  const { sent } = fresh();
  const user = userEvent.setup();
  const here = renderAt("/heinzel");
  const beside = within(await screen.findByRole("complementary", { name: "Chat" }));
  expect(await beside.findByText("Your first Heinzel answers here.")).toBeInTheDocument();
  expect(await box()).toBeInTheDocument();
  here.unmount();
  renderAt("/doctor");
  const chat = within(await screen.findByRole("complementary", { name: "Chat" }));
  await user.type(await box(), `${WISH}{Enter}`);
  expect(await chat.findByRole("textbox", { name: "Message Helmi" })).toBeInTheDocument();
  await waitFor(() => expect(sent).toHaveLength(1));
  expect(sent[0]).toMatchObject({ session_id: helmi, message: WISH, request_id: TYPED });
});

it("keeps the words when hz doesn't answer, and never makes a second one", async () => {
  const { wanted, sent } = fresh([() => ({ status: 503, body: { detail: "gone" } })]);
  const user = userEvent.setup();
  renderAt("/heinzel");
  await user.type(await box(), WISH);
  await user.click(screen.getByRole("button", { name: "Send" }));
  expect(await screen.findByText(/^That did not go through\./)).toHaveAttribute("role", "alert");
  expect(await box()).toHaveValue(WISH);
  expect(sent).toHaveLength(0);
  await user.click(screen.getByRole("button", { name: "Send" }));
  await waitFor(() => expect(sent).toHaveLength(1));
  expect(wanted).toHaveLength(2);
  expect(wanted[1]).toEqual(wanted[0]);
});

it("sends to the Heinzel you talked to last", async () => {
  const fritz = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAW";
  const { wanted, sent } = fresh([], [fritz, helmi]);
  localStorage.setItem("hz.chat.heinzel", fritz);
  const user = userEvent.setup();
  renderAt("/heinzel");
  await user.type(await box(), WISH);
  await user.click(screen.getByRole("button", { name: "Send to Fritz" }));
  await waitFor(() => expect(sent).toHaveLength(1));
  expect(sent[0]).toMatchObject({ session_id: fritz, message: WISH, request_id: TYPED });
  expect(wanted).toHaveLength(0);
});
