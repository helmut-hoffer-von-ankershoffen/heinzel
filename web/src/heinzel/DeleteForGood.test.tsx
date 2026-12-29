// The question before a Heinzel is deleted for good: it names what goes, and only the red button deletes.
import { cleanup, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import { useHeld, useUnsaved, ViewOf } from "@/chat/inside/unsaved";
import { renderPage } from "@/test/heinzelPage";
import { mockApi } from "@/test/render";
import { DeleteForGood } from "./DeleteForGood";

const id = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";
const preview = { session_id: id, name: "Helmi", jobs: ["Morning mail", "Week ahead"], files: 5 };
const gone = {
  session_id: id,
  deleted_at: "2026-12-26T16:00:00Z",
  waits_for: [] as string[],
  stays_on: [] as string[],
};

function Typed() {
  useUnsaved(true);
  return null;
}
function Held() {
  return <output data-testid="held">{useHeld().join()}</output>;
}

afterEach(() => {
  sessionStorage.clear();
  localStorage.clear();
});

function ask(answers: Parameters<typeof mockApi>[0], retired = false) {
  const { calls } = mockApi({ "/api/heinzel/deletion-preview": preview, ...answers });
  const onGone = vi.fn();
  const onClose = vi.fn();
  renderPage(
    <DeleteForGood
      sessionId={id}
      name="Helmi"
      retired={retired}
      opener={{ current: null }}
      onClose={onClose}
      onGone={onGone}
    />,
  );
  const sent = (path: string) => calls.filter((call) => call.url.includes(path) && call.method === "POST");
  return { sent, onGone, onClose };
}

const dialog = async () => within(await screen.findByRole("alertdialog", { name: "Delete Helmi for good?" }));

it("names the Heinzel, its jobs and its files, what stays, and that there is no way back", async () => {
  ask({});
  const said = await dialog();
  expect(
    await said.findByText(/Its jobs end: Morning mail, Week ahead\. The 5 files in this chat go too\./),
  ).toBeVisible();
  expect(said.getByText(/All other notes, files and skills stay, also those Helmi made/)).toBeVisible();
  expect(said.getByText(/what it and other Heinzels or outside agents wrote to each other/)).toBeVisible();
  expect(said.getByText("There is no way back.")).toBeVisible();
  expect(said.getByRole("button", { name: "Keep Helmi" })).toHaveFocus();
});

it("says that jobs and files go when hz can't tell which", async () => {
  ask({
    "/api/heinzel/deletion-preview": () =>
      new Response(JSON.stringify({ error: "The record is damaged" }), { status: 400 }),
  });
  const said = await dialog();
  expect(
    await said.findByText(/Its jobs and the files in this chat go too\. hz can't tell now which they are\./),
  ).toBeVisible();
  expect(said.getByRole("button", { name: "Delete for good" })).toBeEnabled();
});

it("says of one that moved where it goes on, and where its chat from before still is", async () => {
  const bare = { ...preview, jobs: [], files: 0 };
  ask({ "/api/heinzel/deletion-preview": { ...bare, lives_on: "Garden Mac" } });
  const said = await dialog();
  expect(await said.findByText(/^Helmi lives on Garden Mac now and goes on there/)).toBeVisible();
  expect(said.queryByText(/Helmi's page and diary/)).not.toBeInTheDocument();
  cleanup();
  ask({ "/api/heinzel/deletion-preview": { ...bare, came_from: "Old Mac" } });
  const here = await dialog();
  expect(await here.findByText(/before Helmi moved here is still on Old Mac\. Delete it there, too\./)).toBeVisible();
  expect(here.getByText(/Helmi's page and diary/)).toBeVisible();
});

it("deletes with one press and forgets what this browser kept of the chat", async () => {
  sessionStorage.setItem(`hz.composer.${id}`, "a draft");
  localStorage.setItem("hz.chat.heinzel", id);
  localStorage.setItem("hz.width", "300");
  const { sent, onGone } = ask({ "/api/heinzel/delete-for-good": gone });
  const red = (await dialog()).getByRole("button", { name: "Delete for good" });
  await waitFor(() => expect(red).toBeEnabled());
  await userEvent.click(red);
  await waitFor(() => expect(onGone).toHaveBeenCalledOnce());
  expect(await sent("delete-for-good")[0]?.json()).toEqual({ session_id: id, cannot_be_undone: true });
  expect(sessionStorage.getItem(`hz.composer.${id}`)).toBeNull();
  expect(localStorage.getItem("hz.chat.heinzel")).toBeNull();
  expect(localStorage.getItem("hz.width")).toBe("300");
});

it.each([
  { what: "drops", answer: gone, held: "" },
  { what: "keeps, when hz refuses,", answer: () => new Response("{}", { status: 400 }), held: id },
])("$what the words somebody typed in its view and never saved", async ({ answer, held }) => {
  mockApi({ "/api/heinzel/deletion-preview": preview, "/api/heinzel/delete-for-good": answer });
  renderPage(
    <>
      <ViewOf value={id}>
        <Typed />
      </ViewOf>
      <Held />
      <DeleteForGood
        sessionId={id}
        name="Helmi"
        retired={false}
        opener={{ current: null }}
        onClose={() => {}}
        onGone={() => {}}
      />
    </>,
  );
  expect(screen.getByTestId("held")).toHaveTextContent(id);
  const red = (await dialog()).getByRole("button", { name: "Delete for good" });
  await waitFor(() => expect(red).toBeEnabled());
  await userEvent.click(red);
  await waitFor(() => expect(red).toBeEnabled());
  await waitFor(() => expect(screen.getByTestId("held").textContent).toBe(held));
});

it("keeps everything when hz refuses, and says hz's own words", async () => {
  sessionStorage.setItem(`hz.composer.${id}`, "a draft");
  const refusal = "Nothing was deleted: it is still finishing something. Try again in a moment";
  const { onGone } = ask({
    "/api/heinzel/delete-for-good": () => new Response(JSON.stringify({ error: refusal }), { status: 400 }),
  });
  const said = await dialog();
  const red = said.getByRole("button", { name: "Delete for good" });
  await waitFor(() => expect(red).toBeEnabled());
  await userEvent.click(red);
  expect(await said.findByRole("alert")).toHaveTextContent(refusal);
  expect(sessionStorage.getItem(`hz.composer.${id}`)).toBe("a draft");
  expect(onGone).not.toHaveBeenCalled();
});

it("says which Mac still has a copy, and leaves only after that was read", async () => {
  const { onGone } = ask({
    "/api/heinzel/delete-for-good": { ...gone, waits_for: ["Garden Mac"], stays_on: ["Old Mac"] },
  });
  const red = (await dialog()).getByRole("button", { name: "Delete for good" });
  await waitFor(() => expect(red).toBeEnabled());
  await userEvent.click(red);
  const after = within(await screen.findByRole("alertdialog", { name: "Helmi is deleted" }));
  expect(after.getByText(/still on Garden Mac/)).toBeVisible();
  expect(after.getByText(/Old Mac is no longer connected/)).toBeVisible();
  expect(onGone).not.toHaveBeenCalled();
  await userEvent.click(after.getByRole("button", { name: "Close" }));
  expect(onGone).toHaveBeenCalledOnce();
});

it("says so when hz can't tell who still has a copy", async () => {
  const { onGone } = ask({ "/api/heinzel/delete-for-good": { ...gone, copies_unknown: true } });
  const red = (await dialog()).getByRole("button", { name: "Delete for good" });
  await waitFor(() => expect(red).toBeEnabled());
  await userEvent.click(red);
  expect(await screen.findByText("hz can't tell now whether your other Macs still have copies.")).toBeVisible();
  expect(onGone).not.toHaveBeenCalled();
});

it("never offers to keep one that has begun to go", async () => {
  const unfinished = "A command of this chat can't be ended. Restart this Mac";
  const { onGone } = ask({ "/api/heinzel/delete-for-good": { ...gone, deleted_at: null, unfinished } });
  const red = (await dialog()).getByRole("button", { name: "Delete for good" });
  await waitFor(() => expect(red).toBeEnabled());
  await userEvent.click(red);
  const after = within(await screen.findByRole("alertdialog", { name: "Helmi is deleted" }));
  expect(after.getByText(/Restart this Mac\. hz keeps trying by itself\./)).toBeVisible();
  expect(after.queryByRole("button", { name: "Keep Helmi" })).toBeNull();
  await userEvent.click(after.getByRole("button", { name: "Close" }));
  expect(onGone).toHaveBeenCalledOnce();
});

const damaged = (...names: string[]) => names.map((name) => ({ name, changed: "2026-11-03T09:00:00Z" }));

it("names a damaged chat nobody can tell, and deletes it only by its own press", async () => {
  const { sent, onGone } = ask({
    "/api/heinzel/delete-for-good": { ...gone, unclear_chats: damaged("0123456789abcdef") },
    "/api/heinzel/delete-unclear-chat": [],
  });
  const red = (await dialog()).getByRole("button", { name: "Delete for good" });
  await waitFor(() => expect(red).toBeEnabled());
  await userEvent.click(red);
  const after = within(await screen.findByRole("alertdialog", { name: "Helmi is deleted" }));
  expect(after.getByRole("status")).toHaveTextContent(
    "One damaged chat may still hold words of Helmi. It can't be read, so hz can't tell whose it is.",
  );
  expect(after.getByRole("button", { name: "Close" })).toHaveFocus();
  expect(sent("delete-unclear-chat")).toHaveLength(0);
  const too = after.getByRole("button", { name: "Delete that chat, too" });
  expect(too).toHaveAccessibleDescription(/It may be another Heinzel's, and there is no way back/);
  await userEvent.click(too);
  await waitFor(() => expect(after.getByRole("status")).toHaveTextContent(/^That chat is deleted\.$/));
  expect(after.getByRole("status")).toHaveFocus();
  expect(after.queryByRole("button", { name: "Delete that chat, too" })).toBeNull();
  expect(await sent("delete-unclear-chat")[0]?.json()).toEqual({
    session_id: id,
    chat: "0123456789abcdef",
    may_be_of_another: true,
  });
  await userEvent.click(after.getByRole("button", { name: "Close" }));
  expect(onGone).toHaveBeenCalledOnce();
});

it("asks for each damaged chat on its own, and says why one could not go", async () => {
  const { sent } = ask({
    "/api/heinzel/delete-for-good": { ...gone, unclear_chats: damaged("aaaa", "bbbb") },
    "/api/heinzel/delete-unclear-chat": () =>
      new Response(JSON.stringify({ error: "Nothing was deleted: that chat is gone or can be read by now" }), {
        status: 400,
      }),
  });
  const red = (await dialog()).getByRole("button", { name: "Delete for good" });
  await waitFor(() => expect(red).toBeEnabled());
  await userEvent.click(red);
  const after = within(await screen.findByRole("alertdialog", { name: "Helmi is deleted" }));
  expect(after.getByText(/2 damaged chats may still hold words of Helmi/)).toBeVisible();
  const [, second] = after.getAllByRole("button", { name: "Delete that chat, too" });
  await userEvent.click(second as HTMLElement);
  expect(await after.findByRole("alert")).toHaveTextContent("Nothing was deleted");
  expect(await sent("delete-unclear-chat")[0]?.json()).toMatchObject({ chat: "bbbb" });
  expect(after.getAllByRole("button", { name: "Delete that chat, too" })).toHaveLength(2);
});

it("puts it away instead, which can be undone", async () => {
  const { sent, onGone } = ask({ "/api/heinzel/retire": {} });
  await userEvent.click((await dialog()).getByRole("button", { name: "Retire instead" }));
  await waitFor(() => expect(onGone).toHaveBeenCalledOnce());
  expect(sent("delete-for-good")).toHaveLength(0);
});

it("does not offer to put away one that is away already", async () => {
  ask({}, true);
  expect((await dialog()).queryByRole("button", { name: "Retire instead" })).toBeNull();
});
