// Whatever is pressed: what a Heinzel shows of itself is read anew after it, from its own answer and from the list. And
// the net below that: a late read of before, a list that knows more than the open page, a page that knows more than the list.
import { type QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import { act, render, renderHook, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { MemoryRouter } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";
import { useEndAlertRight } from "@/alerts/queries";
import { keys } from "@/api/keys";
import { useAnswerDataQuestion, useHeinzelSessions, useSetHeinzelLevel, useTakeBackData } from "@/api/queries";
import { queryClient } from "@/app/providers";
import { useRoomActions } from "@/chat/inside/useRoom";
import { useChatModel } from "@/chat/model/useChatModel";
import { sessionOptions } from "@/chat/sessionQuery";
import { useChangeFolders, useGivenFolders } from "@/heinzel/folders/folders";
import { type HeinzelChange, type HeinzelChanges, useUndoChange, useUndoOffered } from "@/heinzel/jobs/changes";
import {
  useAnswerAsk,
  useBringBack,
  useChangeJob,
  useDayLimit,
  useRetire,
  useSaveJob,
  useSetRole,
  useTakeBack,
} from "@/heinzel/jobs/queries";
import { useSavePart } from "@/heinzel/mind";
import { useUndoNight } from "@/heinzel/night/queries";
import { useChangeOwn } from "@/heinzel/own/queries";
import { useProfile } from "@/heinzel/page/useProfile";
import { useChangePlaces } from "@/heinzel/places/places";
import { usePressSkill } from "@/heinzel/skills/queries";
import { useTodo } from "@/heinzel/todo/useTodo";
import { useSaveNote } from "@/notes/queries";
import { BLUE, changingHeinzel, RED } from "@/test/changingHeinzel";
import { sessionId, snapshot } from "@/test/heinzelPage";
import { heinzelJobs, job, reads } from "@/test/jobs";
import { mockApi } from "@/test/render";
import { useFollow } from "@/topics/queries";
import { followHeinzels, heinzelChanged, heinzelIs } from "./changed";

afterEach(() => vi.unstubAllGlobals());

/** What its own answer and the list say of it, as every figure and name on the screen does. */
function Shown() {
  const own = useQuery(sessionOptions(sessionId)).data;
  const row = useHeinzelSessions().data?.sessions?.[0];
  return (
    <p data-testid="shown">
      {`${own?.name} ${own?.appearance?.hat} ${own?.state}, ${row?.name} ${row?.appearance?.hat} ${row?.state}`}
    </p>
  );
}
const shows = (what: string) => waitFor(() => expect(screen.getByTestId("shown")).toHaveTextContent(what));
const HELMI = "Helmi red awake, Helmi red awake";
const FRITZ = "Fritz blue awake, Fritz blue awake";

type Press = { path: string; answer: object; use: (id: string) => () => void };
const change = { change_id: "c1", undo: { also: [], result: [] } } as unknown as HeinzelChange;
const offer = { session_id: sessionId, turn_id: "t1", digest: "a".repeat(64) } as HeinzelChanges["offered"][number];
const jobs = heinzelJobs({ session_id: sessionId });
const changes = { session_id: sessionId, changes: [], elsewhere: [], offered: [] };
const PRESSES: Record<string, Press> = {
  "a yes to a question": {
    path: "answer-ask",
    answer: jobs,
    use: (id) => {
      const { mutate } = useAnswerAsk(id);
      return () => mutate({ ask_id: "ask", digest: "a", yes: true });
    },
  },
  "what it is there for": {
    path: "set-role",
    answer: jobs,
    use: (id) => {
      const { mutate } = useSetRole(id);
      return () => mutate({ role: "The garden", saw: "" });
    },
  },
  "a job": {
    path: "save-job",
    answer: jobs,
    use: (id) => {
      const { mutate } = useSaveJob(id);
      return () => mutate({ words: job() });
    },
  },
  "a job's pause": {
    path: "pause-job",
    answer: jobs,
    use: (id) => {
      const { mutate } = useChangeJob(id);
      return () => mutate({ job_id: "j", change: "pause" });
    },
  },
  "what it may use": {
    path: "take-access",
    answer: jobs,
    use: (id) => {
      const { mutate } = useTakeBack(id);
      return () => mutate(reads());
    },
  },
  "its limit for a day": {
    path: "go-on",
    answer: jobs,
    use: (id) => {
      const { mutate } = useDayLimit(id);
      return () => mutate("go-on");
    },
  },
  retiring: {
    path: "retire",
    answer: {},
    use: (id) => {
      const { mutate } = useRetire(id);
      return () => mutate();
    },
  },
  "bringing back": {
    path: "restore",
    answer: {},
    use: (id) => {
      const { mutate } = useBringBack(id);
      return () => mutate();
    },
  },
  "Undo of a change": {
    path: "undo-change",
    answer: changes,
    use: (id) => {
      const { mutate } = useUndoChange(id);
      return () => mutate(change);
    },
  },
  "Undo under an answer": {
    path: "undo-offered",
    answer: changes,
    use: (id) => {
      const { mutate } = useUndoOffered(id);
      return () => mutate(offer);
    },
  },
  "a time of its own": {
    path: "drop-own-entry",
    answer: { session_id: sessionId, entries: [] },
    use: (id) => {
      const { mutate } = useChangeOwn(id);
      return () => mutate({ entry_id: "e", change: "remove" });
    },
  },
  "Undo of a night": {
    path: "undo-dream",
    answer: { session_id: sessionId, nights: [] },
    use: (id) => {
      const { mutate } = useUndoNight(id);
      return () => mutate({ night: "n", number: 1 });
    },
  },
  "its AI": {
    path: "set-level",
    answer: { session_id: sessionId },
    use: (id) => {
      const { mutate } = useSetHeinzelLevel(id);
      return () => mutate({ level: "high" });
    },
  },
  "the model of its chat": {
    path: "set-chat-model",
    answer: { session_id: sessionId, models: [] },
    use: (id) => {
      const { change: model } = useChatModel(id, [], false);
      return () => model.mutate({} as Parameters<typeof model.mutate>[0]);
    },
  },
};

function Pressed({ use }: Pick<Press, "use">) {
  const press = use(sessionId);
  return (
    <button type="button" onClick={press}>
      Press
    </button>
  );
}
/** The folders it was given, by name. */
function Folders() {
  return <p>{useGivenFolders(sessionId).map(({ name }) => name)}</p>;
}
const show = (client: QueryClient, ui = <Shown />) =>
  render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);

describe("every press on a Heinzel", () => {
  // Without the net below: each press has to do it by itself.
  it.each(Object.entries(PRESSES))("reads it anew after %s", async (_name, { path, answer, use }) => {
    const hz = changingHeinzel();
    mockApi({
      ...hz.answers,
      [`/api/heinzel/${path}`]: () => {
        hz.change({ name: "Fritz", appearance: BLUE });
        return answer;
      },
    });
    show(
      queryClient(),
      <>
        <Shown />
        <Pressed use={use} />
      </>,
    );
    await shows(HELMI);
    await userEvent.click(screen.getByRole("button", { name: "Press" }));
    await shows(FRITZ);
  });
});

/** What another window hears. */
function listening() {
  const heard: unknown[] = [];
  const window_ = new BroadcastChannel("hz.heinzel");
  window_.onmessage = ({ data }) => void heard.push(data);
  return { heard, close: () => window_.close() };
}

describe("the other windows of this browser", () => {
  it("hear which Heinzel changed, and nothing about it", async () => {
    mockApi(changingHeinzel().answers);
    const { heard, close } = listening();
    await heinzelChanged(queryClient(), [sessionId]);
    await waitFor(() => expect(heard).toEqual([{ ids: [sessionId] }]));
    close();
  });

  it("hear of a note that was changed, for the page of a Heinzel is one, with its tags", async () => {
    mockApi({ ...changingHeinzel().answers, "/api/heinzel/note-save": {} });
    const { heard, close } = listening();
    show(
      queryClient(),
      <Pressed
        use={() => {
          const { mutate } = useSaveNote();
          return () => mutate({ note: "n-1", text: "", tags: ["garden"] });
        }}
      />,
    );
    await userEvent.click(screen.getByRole("button", { name: "Press" }));
    await waitFor(() => expect(heard).toEqual([{ ids: null }]));
    close();
  });
});

describe("what is pressed about a Heinzel beside its look, words and jobs", () => {
  const PRESSED: Record<string, Omit<Press, "answer"> & { ids: string[] | null; answer?: object }> = {
    "a folder given": {
      path: "give-folder",
      ids: [sessionId],
      answer: { machine: "larch", folders: [] },
      use: (id) => {
        const { mutate } = useChangeFolders(id);
        return () => mutate({ does: "give-folder", path: "/home/a/Garden", change: true });
      },
    },
    "a yes to its data": {
      path: "answer-data-question",
      ids: [sessionId],
      use: (id) => {
        const { mutate } = useAnswerDataQuestion(id);
        return () => mutate({ question: "q", answer: "always" });
      },
    },
    "data taken back": {
      path: "take-back-data",
      ids: [sessionId],
      use: (id) => {
        const { mutate } = useTakeBackData(id);
        return () => mutate("mail");
      },
    },
    "an alert ended": {
      path: "end-alert-right",
      ids: [sessionId],
      use: (id) => {
        const { mutate } = useEndAlertRight(id);
        return () => mutate("r-1");
      },
    },
    "a tick on its list": {
      path: "todo-change",
      ids: [sessionId],
      use: (id) => {
        const { change: ticked } = useTodo(id);
        return () => ticked.mutate({ do: "tick", what: "Water the plants" });
      },
    },
    "what it remembers": {
      path: "note-section-save",
      ids: [sessionId],
      use: (id) => {
        const { mutate } = useSavePart(id);
        return () => mutate({ heading: "What I learned", text: "Tea.", before: "" });
      },
    },
    "a skill switched off": {
      path: "skill-switch",
      ids: null,
      answer: { name: "letters", users: [] },
      use: (id) => {
        const { mutate } = usePressSkill();
        return () => mutate({ name: "letters", press: { do: "switch", heinzel: id, on: false } });
      },
    },
  };

  it.each(Object.entries(PRESSED))(
    "is told to the other windows after %s",
    async (_name, { path, ids, answer, use }) => {
      mockApi({
        ...changingHeinzel().answers,
        "/api/heinzel/todo": { session_id: sessionId, items: [] },
        [`/api/heinzel/${path}`]: answer ?? { session_id: sessionId },
      });
      const { heard, close } = listening();
      show(queryClient(), <Pressed use={use} />);
      await userEvent.click(screen.getByRole("button", { name: "Press" }));
      await waitFor(() => expect(heard).toEqual([{ ids }]));
      close();
    },
  );

  it("is read anew in a window that hears of it", async () => {
    let folders = ["Garden"];
    mockApi({
      ...changingHeinzel().answers,
      "/api/heinzel/given-folders": () => ({
        machine: "this Mac",
        folders: folders.map((name) => ({ name, path: `/home/a/${name}`, change: false, why: "" })),
      }),
    });
    const client = queryClient();
    const stop = followHeinzels(client);
    show(client, <Folders />);
    expect(await screen.findByText("Garden")).toBeInTheDocument();
    folders = ["Letters"];
    const other = new BroadcastChannel("hz.heinzel");
    other.postMessage({ ids: [sessionId] });
    expect(await screen.findByText("Letters")).toBeInTheDocument();
    other.close();
    stop();
  });
});

describe("the net below every press", () => {
  /** hz, whose answers for its own page can be held back. */
  function held() {
    const hz = changingHeinzel();
    const waiting: (() => void)[] = [];
    let hold = false;
    const counted = { session: 0, sessions: 0 };
    mockApi({
      ...hz.answers,
      "/api/heinzel/session": async () => {
        counted.session += 1;
        const read = hz.session();
        if (hold) await new Promise<void>((done) => waiting.push(done));
        return read;
      },
      "/api/heinzel/sessions": () => {
        counted.sessions += 1;
        return { sessions: [hz.row()] };
      },
    });
    return {
      ...hz,
      counted,
      hold: (now: boolean) => {
        hold = now;
      },
      letGo: async () => {
        await waitFor(() => expect(waiting.length).toBeGreaterThan(0));
        await act(async () => {
          for (const go of waiting.splice(0)) go();
          await new Promise((done) => setTimeout(done, 20));
        });
      },
    };
  }

  it("never lets a read of before put the old look back over an answer", async () => {
    const hz = held();
    const client = queryClient();
    show(client);
    await shows(HELMI);
    hz.hold(true);
    void client.refetchQueries({ queryKey: keys.heinzel.session(sessionId) }); // began before the press
    await waitFor(() => expect(hz.counted.session).toBe(2));
    hz.change({ name: "Fritz", appearance: BLUE });
    act(() => heinzelIs(client, hz.session() as Parameters<typeof heinzelIs>[1]));
    await shows(FRITZ);
    await hz.letGo();
    await shows(FRITZ);
  });

  it("does not put an answer to an older press over a newer one", async () => {
    const hz = held();
    const client = queryClient();
    show(client);
    await shows(HELMI);
    const older = hz.session() as Parameters<typeof heinzelIs>[1];
    hz.change({ name: "Fritz", appearance: BLUE });
    act(() => heinzelIs(client, hz.session() as Parameters<typeof heinzelIs>[1]));
    act(() => heinzelIs(client, older));
    await shows(FRITZ);
  });

  it("begins the very first read anew when it was out before the change", async () => {
    const hz = held();
    const client = queryClient();
    hz.hold(true);
    show(client);
    await waitFor(() => expect(hz.counted.session).toBe(1));
    hz.change({ name: "Fritz", appearance: BLUE });
    hz.hold(false);
    act(() => void heinzelChanged(client, [sessionId]));
    await shows(FRITZ);
    await hz.letGo();
    await shows(FRITZ);
  });

  it("reads its page anew when the list knows more, once, also when hz still answers as before", async () => {
    const hz = held();
    const client = queryClient();
    const stop = followHeinzels(client);
    show(client);
    await shows(HELMI);
    const now = { ...hz.row(), name: "Fritz", last_seq: 99 }; // the page's answer stays behind
    const { session } = hz.counted;
    act(() => void client.setQueryData(keys.heinzel.sessions, { sessions: [now] }));
    await waitFor(() => expect(hz.counted.session).toBe(session + 1));
    await act(() => new Promise((done) => setTimeout(done, 100)));
    expect(hz.counted.session).toBe(session + 1);
    stop();
  });

  it("reads anew as soon as hz says that one changed elsewhere, and not at its first word", async () => {
    const hz = held();
    const client = queryClient();
    const stop = followHeinzels(client);
    show(client);
    await shows(HELMI);
    const says = (mark: string) =>
      act(() => void window.dispatchEvent(new CustomEvent("hz:heinzels", { detail: mark })));
    const { session } = hz.counted;
    hz.change({ name: "Fritz", appearance: BLUE }); // the CLI, the phone, another browser
    says("1");
    says("1"); // the same stream, opened anew
    await act(() => new Promise((done) => setTimeout(done, 100)));
    expect(hz.counted.session).toBe(session);
    says("2");
    await shows(FRITZ);
    stop();
  });

  it("asks nothing when the list only counts more of its record", async () => {
    const hz = held();
    const client = queryClient();
    const stop = followHeinzels(client);
    show(client);
    await shows(HELMI);
    const { session } = hz.counted;
    act(() => void client.setQueryData(keys.heinzel.sessions, { sessions: [{ ...hz.row(), last_seq: 99 }] }));
    await act(() => new Promise((done) => setTimeout(done, 100)));
    expect(hz.counted.session).toBe(session);
    stop();
  });

  it("looks again when what was being read is there and is still of before", async () => {
    const hz = held();
    const client = queryClient();
    const stop = followHeinzels(client);
    show(client);
    await shows(HELMI);
    hz.hold(true);
    void client.refetchQueries({ queryKey: keys.heinzel.session(sessionId) });
    await waitFor(() => expect(hz.counted.session).toBe(2));
    hz.change({ name: "Fritz", appearance: BLUE });
    await act(() => client.refetchQueries({ queryKey: keys.heinzel.sessions }));
    hz.hold(false);
    await hz.letGo();
    await shows(FRITZ);
    stop();
  });

  it("shows in the list at once what its own page has just read", async () => {
    const hz = held();
    const client = queryClient();
    const stop = followHeinzels(client);
    show(client);
    await shows(HELMI);
    const { sessions } = hz.counted;
    hz.change({ name: "Fritz", appearance: BLUE });
    await act(() => client.refetchQueries({ queryKey: keys.heinzel.session(sessionId) }));
    await shows(FRITZ);
    expect(hz.counted.sessions).toBe(sessions);
    hz.change({ name: "Helmi", appearance: RED });
    await act(() => client.refetchQueries({ queryKey: keys.heinzel.session(sessionId) }));
    await shows(HELMI);
    stop();
  });
});

const READS = ["session", "sessions", "jobs", "changes", "level", "chat-model", "tool-places", "chat-context"];
/** What hz is asked to read is never answered; a press is, when it is told to. `sent`: what was pressed. */
function pressesOnly(path: string, answer: unknown) {
  let tell = () => {};
  const sent: unknown[] = [];
  mockApi({
    [`/api/heinzel/${path}`]: async (request: Request) => {
      sent.push(await request.clone().json());
      await new Promise<void>((go) => {
        tell = go;
      });
      return answer;
    },
    ...Object.fromEntries(READS.map((read) => [`/api/heinzel/${read}`, () => new Promise(() => {})])),
  });
  const answers = async () => {
    await waitFor(() => expect(sent).not.toHaveLength(0));
    await act(async () => tell());
  };
  return { sent, answers };
}

const inApp =
  (client: QueryClient) =>
  ({ children }: { children: ReactNode }) => (
    <MemoryRouter>
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    </MemoryRouter>
  );

const folder = { name: "Garden", path: "/home/a/Garden", why: "" };
const skill = {
  name: "letters",
  users: [{ heinzel: sessionId, name: "Helmi", off: false, jobs: [], last: null, times: 0 }],
};
const topic = { topic: "garden", followers: [], messages: 1, notes: 0, you_follow: false };
const wiki = { place: "wiki", name: "Wiki", state: "ready", off_here: false };
const opus = { model: "opus", title: "Opus" };
const small = { model: "haiku", title: "Haiku" };
const offers = [opus, small].map((one) => ({
  ...one,
  usable: true,
  line: "",
  why_not: "",
  efforts: [],
  usual_effort: null,
}));

type Row = {
  key: readonly unknown[];
  was: object;
  /** How hz answers, and what the answer then shows. */
  now: object;
  /** What of it has to be right, where that is not all. */
  counts?: object;
  path: string;
  use: () => () => void;
  /** Not shown before hz has answered: only hz knows what comes of it. */
  waits?: true;
};
/** Every press that puts hz's answer where it is read, with the read it must not be undone by. */
const LATE: Record<string, Row> = {
  "a look": {
    key: keys.heinzel.session(sessionId),
    was: { ...snapshot, appearance: RED, last_seq: 4 },
    now: { ...snapshot, appearance: BLUE, last_seq: 5, profile_revision: 2 },
    counts: { appearance: BLUE, session_id: sessionId },
    path: "profile",
    use: () => {
      const { change } = useProfile({ ...snapshot, appearance: RED, last_seq: 4 } as typeof snapshot);
      return () => change({ name: snapshot.name, appearance: BLUE });
    },
  },
  "a folder it may change": {
    key: keys.heinzel.givenFolders(sessionId),
    was: { machine: "larch", folders: [{ ...folder, change: false }] },
    now: { machine: "larch", folders: [{ ...folder, change: true }] },
    path: "give-folder",
    use: () => {
      const { mutate } = useChangeFolders(sessionId);
      return () => mutate({ does: "give-folder", path: folder.path, change: true });
    },
  },
  "how hard it thinks": {
    key: keys.heinzel.level(sessionId),
    was: { session_id: sessionId, level: "auto", provider: null, model: null },
    now: { session_id: sessionId, level: "high", provider: null, model: null },
    path: "set-level",
    use: () => {
      const { mutate } = useSetHeinzelLevel(sessionId);
      return () => mutate({ level: "high" });
    },
  },
  "the model of its chat": {
    key: keys.heinzel.chatModel(sessionId),
    was: { session_id: sessionId, models: offers, next: { ...small, effort: null, effort_title: null } },
    now: { session_id: sessionId, models: offers, next: { ...opus, effort: null, effort_title: null } },
    path: "set-chat-model",
    use: () => {
      const { choose } = useChatModel(sessionId, [], false);
      return () => choose({ model: "opus" });
    },
  },
  "a skill switched off": {
    key: keys.heinzel.skills.one("letters", null),
    was: skill,
    now: { ...skill, users: skill.users.map((one) => ({ ...one, off: true })) },
    path: "skill-switch",
    use: () => {
      const { mutate } = usePressSkill();
      return () => mutate({ name: "letters", press: { do: "switch", heinzel: sessionId, on: false } });
    },
  },
  "a place switched off in its chat": {
    key: keys.heinzel.toolPlaces.of(sessionId),
    was: { here: true, machine: "larch", hidden: [], places: [wiki] },
    now: { here: true, machine: "larch", hidden: [], places: [{ ...wiki, off_here: true }] },
    path: "switch-place",
    use: () => {
      const { mutate } = useChangePlaces();
      return () => mutate({ does: "switch-place", place: "wiki", on: false, session_id: sessionId });
    },
  },
  "a topic followed": {
    key: keys.heinzel.topics.all,
    was: { topics: [topic], missing: [] },
    now: { topics: [{ ...topic, you_follow: true }], missing: [] },
    path: "topic-follow",
    use: () => {
      const { mutate } = useFollow("garden");
      return () => mutate({ stop: false });
    },
  },
  "when its talk is summed up": {
    key: keys.heinzel.room.of(sessionId, ""),
    was: { session_id: sessionId, lengths: [], sums_up_at: null },
    now: { session_id: sessionId, lengths: [], sums_up_at: 40 },
    path: "sum-up-at",
    use: () => {
      const { sumUpAt } = useRoomActions(sessionId, [], () => {});
      return () => sumUpAt(40);
    },
  },
  "what it may bring up": {
    key: keys.heinzel.alertRights(sessionId),
    was: { session_id: sessionId, rights: [{ right_id: "r-1" }] },
    now: { session_id: sessionId, rights: [] },
    path: "end-alert-right",
    use: () => {
      const { mutate } = useEndAlertRight(sessionId);
      return () => mutate("r-1");
    },
    waits: true,
  },
  "a card": {
    key: keys.heinzel.jobs(sessionId),
    was: { ...jobs, role: "" },
    now: { ...jobs, role: "The garden" },
    path: "answer-ask",
    use: () => {
      const { mutate } = useAnswerAsk(sessionId);
      return () => mutate({ ask_id: "ask", digest: "a", yes: true });
    },
    waits: true,
  },
  "Undo of a change": {
    key: keys.heinzel.changes(sessionId),
    was: { ...changes, changes: [change] },
    now: { ...changes, changes: [{ ...change, undone: true }] },
    path: "undo-change",
    use: () => {
      const { mutate } = useUndoChange(sessionId);
      return () => mutate(change);
    },
    waits: true,
  },
};

describe("a press shows at once, and nothing from before it comes back", () => {
  it.each(Object.entries(LATE))("%s", async (_name, { key, was, now, counts, path, use, waits }) => {
    const client = queryClient();
    const right = counts ?? now;
    const { sent, answers } = pressesOnly(path, now);
    client.setQueryData(key, was);
    const shown = () => client.getQueryData(key);
    // hz has read this before the press, and its answer comes long after.
    let late = () => {};
    const read = client.fetchQuery({ queryKey: key, queryFn: () => new Promise((go) => (late = () => go(was))) });
    read.catch(() => undefined);
    const { result } = renderHook(use, { wrapper: inApp(client) });
    await act(async () => result.current());
    if (waits) expect(shown()).toEqual(was);
    else await waitFor(() => expect(shown()).toMatchObject(right));
    await answers();
    await waitFor(() => expect(shown()).toMatchObject(right));
    await act(async () => late());
    expect(shown()).toMatchObject(right);
    expect(sent).toHaveLength(1);
  });
});

describe("the page of another Heinzel beside the chat in which it is pressed", () => {
  const chat = "hz-01ARZ3NDEKTSV4RRFFQ69G5FBB";
  const row = {
    ...{ session_id: sessionId, name: "Helmi", state: "awake", updated_at: "2026-03-04T06:25:00Z", waiting_count: 0 },
    ...{ runs_last_hour: 0, queued_runs: 0, last_run_failed: false, activity: "idle", mood: null },
  };
  const itself = (seq: number, look: object) => ({ ...snapshot, ...look, last_seq: seq, profile_revision: seq });
  const told = (look: object) => ({
    number: 0,
    all: false,
    shared: [],
    heinzels: [
      {
        ...{ number: 1_800_000_000_000, parts: ["self", "changes"], profile_revision: 5, role: "", tags: [], asks: [] },
        now: { ...row, ...look, last_seq: 5 },
        intelligence: { level: "auto", provider: null, model: null },
      },
    ],
  });
  const blue = { name: "Fritz", appearance: BLUE };
  const rows: Record<string, { path: string; answer: object; use: () => () => void; shows: string }> = {
    "a yes to its card": {
      path: "answer-ask",
      answer: { ...heinzelJobs({ session_id: chat }), news: told(blue) },
      use: () => {
        const { mutate } = useAnswerAsk(chat);
        return () => mutate({ ask_id: "ask", digest: "a", yes: true });
      },
      shows: FRITZ,
    },
    "Undo of its change": {
      path: "undo-change",
      answer: { ...changes, news: told(blue) },
      use: () => {
        const { mutate } = useUndoChange(sessionId);
        return () => mutate(change);
      },
      shows: FRITZ,
    },
    "the Undo hz put under an answer": {
      path: "undo-offered",
      answer: { ...changes, session_id: chat, news: told(blue) },
      use: () => {
        const { mutate } = useUndoOffered(chat);
        return () => mutate(offer);
      },
      shows: FRITZ,
    },
    "bringing it back": {
      path: "restore",
      answer: itself(5, blue),
      use: () => {
        const { mutate } = useBringBack(sessionId, chat);
        return () => mutate();
      },
      shows: FRITZ,
    },
    "retiring it": {
      path: "retire",
      answer: itself(5, { appearance: RED, state: "retired" }),
      use: () => {
        const { mutate } = useRetire(sessionId, chat);
        return () => mutate();
      },
      shows: "Helmi red retired, Helmi red retired",
    },
  };

  it.each(Object.entries(rows))("is right with the answer to %s, before anything is read", async (_, one) => {
    const client = queryClient();
    const { answers } = pressesOnly(one.path, one.answer);
    client.setQueryData(keys.heinzel.session(sessionId), itself(4, { appearance: RED }));
    client.setQueryData(keys.heinzel.sessions, { sessions: [{ ...row, appearance: RED, last_seq: 4 }] });
    render(
      <>
        <Shown />
        <Pressed use={one.use} />
      </>,
      { wrapper: inApp(client) },
    );
    await shows(HELMI);
    await userEvent.click(screen.getByRole("button", { name: "Press" }));
    await answers();
    await shows(one.shows);
  });
});
