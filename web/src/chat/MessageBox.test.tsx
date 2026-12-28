// The message box on the page of the Heinzels: the first message makes one and is sent to it; later ones go to the one
// talked to last (ADR 0157, 0194).
import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it } from "vitest";
import { base } from "@/test/chat";
import { heinzelJobs, job, view } from "@/test/jobs";
import { mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";

const helmi = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";
const WISH = "Tell me the time every hour.";

const nameOf = (id: string) => (id === helmi ? "Helmi" : "Fritz");
const snapshot = (id: string) => ({ session_id: id, heinzel_id: id, name: nameOf(id), messages: [] });

/** A fresh hz: the list is empty until the first Heinzel is made; `answers` says how each creation goes. */
function fresh(
  answers: (() => object | null)[] = [],
  there: string[] = [],
  lost: (() => object)[] = [],
  extra: object = {},
) {
  const listed = [...there];
  const wanted: { request_id: string; name: string }[] = [];
  const sent: { session_id: string; request_id: string; message: string }[] = [];
  const saved: { session_id: string; title: string; task: string }[] = [];
  const jobs = (id: string) =>
    heinzelJobs({
      session_id: id,
      role: "",
      jobs: saved.map(({ title, task }) => view({ job: job({ job_id: "job-new", title, task }), last_run: null })),
    });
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
    "/api/heinzel/jobs": (request: Request) => jobs(new URL(request.url).searchParams.get("session_id") ?? ""),
    "/api/heinzel/save-job": async (request: Request) => {
      const body = await request.clone().json();
      saved.push(body);
      return lost.shift()?.() ?? jobs(body.session_id);
    },
    "/api/heinzel/chat": async (request: Request) => {
      const body = await request.clone().json();
      sent.push(body);
      return { session_id: body.session_id, request_id: body.request_id, disposition: "queued", inbox_position: 1 };
    },
    ...extra,
  });
  return { wanted, sent, saved };
}

beforeEach(() => {
  localStorage.clear();
  sessionStorage.clear();
});

/** hz counts what comes under the id of a link as somebody else's words (ADR 0198): this was typed here. */
const TYPED = expect.not.stringMatching(/^link-/);
const box = () => screen.findByRole("textbox", { name: /^(Say what you want done\.|What should Helmi do for you\?)$/ });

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

it("shows who will come and three examples; a press on one makes it, with that to do, and opens its page", async () => {
  const { wanted, sent, saved } = fresh([], [], [() => ({ status: 503, body: { error: "gone" } })]);
  const user = userEvent.setup();
  const { router } = renderAt("/heinzel");
  expect(await screen.findByText("Your new Heinzel: a little helper that works for you.")).toBeInTheDocument();
  const list = within(await screen.findByRole("list", { name: "Or press one, and Helmi does it from then on:" }));
  expect(list.getAllByRole("button")).toHaveLength(3);
  expect(wanted).toHaveLength(0);
  const thought = { name: "Every morning at 7: one good thought for the day" };
  await user.click(list.getByRole("button", thought));
  // hz took it and its answer was lost: it says so, and the next press finds the same Heinzel and the same job.
  expect(await screen.findByText("That did not go through. Press it again.")).toHaveAttribute("role", "alert");
  await user.click(await screen.findByRole("button", thought));
  expect(await screen.findByText("Helmi does this from now on.")).toBeInTheDocument();
  expect(router.state.location.pathname).toBe(`/heinzel/${helmi}`);
  expect(saved).toHaveLength(1);
  expect(saved[0]).toMatchObject({ session_id: helmi, title: "A good thought", at: ["07:00"], tell: "every-time" });
  expect(new Set(wanted.map(({ request_id }) => request_id)).size).toBe(1);
  expect(sent).toHaveLength(0);
});

it("makes another one with its first message, with a name and a look nobody here has", async () => {
  const { wanted, sent } = fresh([], [helmi]);
  const user = userEvent.setup();
  const { router } = renderAt("/heinzel");
  await user.click(await screen.findByRole("button", { name: "New Heinzel" }));
  const field = await screen.findByRole("textbox", { name: "What should Fritz do for you?" });
  expect(field).toHaveFocus();
  await user.type(field, `${WISH}{Enter}`);
  await waitFor(() => expect(sent).toHaveLength(1));
  expect(wanted).toHaveLength(1);
  expect(wanted[0]).toMatchObject({ name: "Fritz" });
  await waitFor(() => expect(router.state.location.search).toBe(`?chat=${helmi}`));
});

it("leaves nothing behind when somebody only looked at a new one", async () => {
  const { wanted } = fresh([], [helmi]);
  const user = userEvent.setup();
  renderAt("/heinzel?create=1");
  await user.click(await screen.findByRole("button", { name: "Not now" }));
  expect(await screen.findByRole("button", { name: "Send to Helmi" })).toBeInTheDocument();
  expect(screen.queryByRole("textbox", { name: "What should Fritz do for you?" })).not.toBeInTheDocument();
  expect(wanted).toHaveLength(0);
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

it.each([
  ["not signed in", true],
  ["signed in", false],
])("says before the first message whether the AI waits for a sign-in: %s", async (status, says) => {
  const option = { name: "claude-code", title: "Claude Code", heinzels: true, models: [], fix: "claude auth login" };
  const access = { selected: "claude-code", options: [{ ...option, status, detail: "" }], uses: [] };
  fresh([], [], [], { "/api/ai/access/list": access });
  renderAt("/heinzel");
  await box();
  if (says) {
    expect(
      await screen.findByText("Your first Heinzel can’t answer yet: Claude Code needs you to sign in."),
    ).toBeVisible();
    expect(screen.getByText("claude auth login")).toBeVisible();
  } else {
    await new Promise((done) => setTimeout(done, 100));
    expect(screen.queryByText(/can’t answer yet/)).toBeNull();
  }
});

it("takes what hz takes as one message, and leaves a longer paste out whole with a word", async () => {
  fresh();
  renderAt("/heinzel");
  const field = (await box()) as HTMLTextAreaElement;
  expect(field.maxLength).toBe(32_000);
  const words = (length: number) => ({ clipboardData: { files: [], getData: () => "a".repeat(length) } });
  expect(fireEvent.paste(field, words(32_000))).toBe(true);
  expect(fireEvent.paste(field, words(32_001))).toBe(false);
  expect(screen.getByRole("alert")).toHaveTextContent(
    "Not pasted: the message would have 32,001 characters, and one takes 32,000.",
  );
});
