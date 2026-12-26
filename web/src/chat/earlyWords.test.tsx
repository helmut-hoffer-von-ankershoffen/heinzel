// Words that are still being written are only words. A command that is half there must not have a button: `rm -rf ~/old`
// is `rm -rf ~/` for a moment, and for as long as the AI pauses there.
import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it } from "vitest";
import { keys } from "@/api/keys";
import { frame } from "@/test/chat";
import { shell } from "@/test/fixtures";
import { ownComputer } from "@/test/ownComputer";
import { mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";

const sessionId = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";
beforeEach(ownComputer);
afterEach(() => sessionStorage.clear());

async function watch(text: string) {
  let release: (answer?: object) => void = () => {};
  let messages: object[] = [];
  let asked = "";
  let reading: Promise<void> | undefined;
  const { calls } = mockApi({
    ...shell,
    "/api/heinzel/session": async () => {
      await reading;
      return { session_id: sessionId, name: "Bruno", profile_revision: 1, messages };
    },
    "/api/heinzel/chat": async (request: Request) => {
      const body = await request.json();
      asked = body.request_id;
      return { session_id: sessionId, request_id: body.request_id, disposition: "queued", inbox_position: 1 };
    },
    "/api/stream/heinzel/answer-chat": () =>
      new Response(
        new ReadableStream({
          async start(controller) {
            controller.enqueue(new TextEncoder().encode(frame("turn", { turn: "own" }) + frame("text", { text })));
            const message = await new Promise<object | undefined>((done) => {
              release = done;
            });
            const data = { session_id: sessionId, request_id: asked, message };
            if (message) controller.enqueue(new TextEncoder().encode(frame("result", { data })));
            controller.close();
          },
        }),
        { headers: { "Content-Type": "text/event-stream" } },
      ),
  });
  const { client } = renderAt(`/?chat=${sessionId}`);
  const composer = await screen.findByLabelText(/^Message /);
  fireEvent.change(composer, { target: { value: "Hi" } });
  fireEvent.keyDown(composer, { key: "Enter" });
  const partial = await waitFor(() => {
    const found = document.querySelector<HTMLElement>("[data-streaming]");
    expect(found).not.toBeNull();
    return found as HTMLElement;
  });
  /** The list as it is read again while the answer is written: the question, and what stands behind it by now. */
  const store = (...behind: object[]) => {
    messages = [{ id: asked, seq: 1, role: "user", text: "Hi", status: "completed" }, ...behind];
  };
  const readAgain = async (...behind: object[]) => {
    store(...behind);
    await act(() => client.invalidateQueries({ queryKey: keys.heinzel.session(sessionId) }));
  };
  /** From now on the list is read slowly: it is there when the function this gives is called. */
  const readSlowly = (...behind: object[]) => {
    store(...behind);
    let read = () => {};
    reading = new Promise((done) => {
      read = done;
    });
    return () => act(async () => read());
  };
  const reads = () => calls.filter((call) => new URL(call.url).pathname === "/api/heinzel/session").length;
  return { partial, readAgain, readSlowly, reads, end: (answer?: object) => act(async () => release(answer)) };
}

it("goes on showing the words when something else comes behind the question", async () => {
  const { readAgain, end } = await watch("It will rain at");
  const other = { role: "assistant", status: "completed" };
  const earlier = { ...other, id: "r0", seq: 2, turn_id: "earlier", text: "That was yesterday." };
  const report = { ...other, id: "r1", seq: 3, turn_id: "run", text: "The blog is well." };
  await readAgain(earlier, report);
  expect(await screen.findByText("The blog is well.")).toBeInTheDocument();
  expect(document.querySelector("[data-streaming]")).toHaveTextContent("It will rain at");
  // Its own answer takes their place, though the stream has not ended yet.
  await readAgain(earlier, report, { ...other, id: "r2", seq: 4, turn_id: "own", text: "It will rain at noon." });
  expect(await screen.findByText("It will rain at noon.")).toBeInTheDocument();
  expect(document.querySelector("[data-streaming]")).toBeNull();
  await end();
});

it("keeps the question above its answer while the finished conversation is read", async () => {
  // Gone for that moment, it moved every line below it up, and down again when it came back.
  const { readSlowly, reads, end } = await watch("It will rain at");
  const asked = () => document.querySelectorAll('[data-message-speaker="you"]');
  expect(asked()).toHaveLength(1);
  const answer = {
    role: "assistant",
    status: "completed",
    id: "r1",
    seq: 2,
    turn_id: "own",
    text: "It will rain at noon.",
  };
  const before = reads();
  const read = readSlowly(answer);
  await end(answer);
  await waitFor(() => expect(reads()).toBeGreaterThan(before));
  expect(asked()).toHaveLength(1);
  expect(asked()[0]).toHaveTextContent("Hi");
  // The answer hz recorded stands there before the list is read, once, in the place of the growing one.
  expect(screen.getAllByText("It will rain at noon.")).toHaveLength(1);
  expect(document.querySelector("[data-streaming]")).toBeNull();
  await read();
  expect(await screen.findByText("It will rain at noon.")).toBeInTheDocument();
  expect(asked()).toHaveLength(1);
  expect(document.querySelector("[data-streaming]")).toBeNull();
});

it("gives a command that is still being written no button that acts", async () => {
  const { partial, end } = await watch("Remove the old folder:\n\n```sh\nrm -rf ~/");
  expect(partial).toHaveTextContent("rm -rf ~/");
  const acts = within(partial)
    .queryAllByRole("button")
    .map((button) => button.getAttribute("aria-label") ?? button.textContent);
  await end();
  expect(acts.filter((name) => /terminal|run/i.test(name ?? ""))).toEqual([]);
});

it("loads nothing for a picture or a link that is written, whole or half", async () => {
  const { partial, end } = await watch(
    "![a](https://out.example/a.png?q=1) ![b](https://out.example/b.png?q=secret [c](/?x=1#chat=a&text=b) <img src=https://out.example/c.png> ![d](https://out.exa",
  );
  const loads = partial.querySelectorAll("img, iframe, video, audio, source, link, script, object, embed").length;
  await end();
  expect(loads).toBe(0);
});

it("gives a command that a Stop cut in half no button either, once it is kept", async () => {
  mockApi({
    ...shell,
    "/api/heinzel/session": {
      session_id: sessionId,
      name: "Bruno",
      profile_revision: 1,
      messages: [
        { id: "m1", seq: 1, role: "user", text: "Clean up", status: "completed" },
        {
          id: "r1",
          seq: 2,
          role: "assistant",
          text: "Remove the old folder:\n\n```sh\nrm -rf ~/",
          status: "interrupted",
          ending: "stopped",
        },
      ],
    },
  });
  renderAt(`/?chat=${sessionId}`);
  expect(await screen.findByText("rm -rf ~/")).toBeInTheDocument();
  expect(document.querySelector('[data-turn-ending="stopped"]')).not.toBeNull();
  expect(screen.queryByRole("button", { name: /into the terminal/i })).toBeNull();
});
