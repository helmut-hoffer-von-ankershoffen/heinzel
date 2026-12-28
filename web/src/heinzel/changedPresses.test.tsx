// Whatever is pressed: a Heinzel stands as it is now after it, in its own answer and in the list. And the net below
// that: a late read of before, a list that knows more than the open page, a page that knows more than the list.
import { type QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { useEndAlertRight } from "@/alerts/queries";
import { keys } from "@/api/keys";
import { useAnswerDataQuestion, useHeinzelSessions, useSetHeinzelLevel, useTakeBackData } from "@/api/queries";
import { queryClient } from "@/app/providers";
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
import { usePressSkill } from "@/heinzel/skills/queries";
import { useTodo } from "@/heinzel/todo/useTodo";
import { useSaveNote } from "@/notes/queries";
import { BLUE, changingHeinzel, RED } from "@/test/changingHeinzel";
import { sessionId } from "@/test/heinzelPage";
import { heinzelJobs, job, reads } from "@/test/jobs";
import { mockApi } from "@/test/render";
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
      return () => mutate({ expectedRevision: 1 });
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

describe.each([
  ["an hz that tells what changed", true],
  ["an hz from before, which only answers", false],
])("every press on a Heinzel, with %s", (_hz, tells) => {
  // Without the stream: each press has to do it by itself.
  it.each(Object.entries(PRESSES))("shows it as it is after %s", async (_name, { path, answer, use }) => {
    const hz = changingHeinzel();
    mockApi(
      {
        ...hz.answers,
        [`/api/heinzel/${path}`]: () => {
          hz.change({ name: "Fritz", appearance: BLUE });
          return answer;
        },
      },
      tells ? hz.number : undefined,
    );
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
      answer: { name: "letters" },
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

  it("needs no word to the other windows in an hz that tells them", async () => {
    const hz = changingHeinzel();
    mockApi(hz.answers, hz.number);
    const { heard, close } = listening();
    const client = queryClient();
    show(client);
    await shows(HELMI);
    await heinzelChanged(client, [sessionId]);
    await act(() => new Promise((done) => setTimeout(done, 50)));
    expect(heard).toEqual([]);
    close();
  });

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
  /** hz, whose answers for its own page can be held back; each has the number from before it began, as there. */
  function held() {
    const hz = changingHeinzel();
    const waiting: (() => void)[] = [];
    let hold = false;
    const counted = { session: 0, sessions: 0 };
    mockApi(
      {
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
      },
      hz.number,
    );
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
  let stop = () => {};
  afterEach(() => stop());
  async function open(client = queryClient()) {
    stop = followHeinzels(client);
    show(client);
    await shows(HELMI);
    return client;
  }
  const soon = (ms = 100) => act(() => new Promise((done) => setTimeout(done, ms)));

  it("never lets a read of before put the old look back over an answer", async () => {
    const hz = held();
    const client = await open();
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
    const client = await open();
    const older = hz.session() as Parameters<typeof heinzelIs>[1];
    hz.change({ name: "Fritz", appearance: BLUE });
    act(() => heinzelIs(client, hz.session() as Parameters<typeof heinzelIs>[1]));
    act(() => heinzelIs(client, older));
    await shows(FRITZ);
  });

  it("is not fooled by a very first read that was out before the change", async () => {
    const hz = held();
    const client = queryClient();
    stop = followHeinzels(client);
    hz.hold(true);
    show(client);
    await waitFor(() => expect(hz.counted.session).toBe(1));
    hz.change({ name: "Fritz", appearance: BLUE });
    hz.hold(false);
    act(() => hz.stream());
    await hz.letGo();
    await shows(FRITZ);
  });

  it("begins the very first read anew in an hz from before", async () => {
    const hz = changingHeinzel();
    let go = () => {};
    let read = 0;
    mockApi({
      ...hz.answers,
      "/api/heinzel/session": async () => {
        const now = hz.session();
        read += 1;
        if (read === 1) await new Promise<void>((done) => (go = done));
        return now;
      },
    });
    const client = queryClient();
    show(client);
    await waitFor(() => expect(read).toBe(1));
    hz.change({ name: "Fritz", appearance: BLUE });
    act(() => void heinzelChanged(client, [sessionId]));
    await shows(FRITZ);
    await act(async () => go());
    await shows(FRITZ);
  });

  it("shows on its page what the list knows, and the other way round, without a read", async () => {
    const hz = held();
    const client = await open();
    hz.change({ name: "Fritz", appearance: BLUE });
    await act(() => client.refetchQueries({ queryKey: keys.heinzel.sessions }));
    await shows(FRITZ);
    expect(hz.counted.session).toBe(1);
    const { sessions } = hz.counted;
    hz.change({ name: "Helmi", appearance: RED });
    await act(() => client.refetchQueries({ queryKey: keys.heinzel.session(sessionId) }));
    await shows(HELMI);
    expect(hz.counted.sessions).toBe(sessions);
  });

  it("shows what the stream says at once, and asks for no more than was told", async () => {
    const hz = held();
    await open();
    const { session, sessions } = hz.counted;
    hz.change({ name: "Fritz", appearance: BLUE }); // the CLI, the phone, another browser
    act(() => hz.stream());
    await shows(FRITZ);
    act(() => hz.stream()); // the same stream, opened anew
    await soon();
    expect(hz.counted).toEqual({ session, sessions });
  });

  it("asks once for what it has missed when the stream says that it can't tell", async () => {
    const hz = held();
    await open();
    hz.change({ name: "Fritz", appearance: BLUE });
    act(() => {
      window.dispatchEvent(new CustomEvent("hz:heinzels", { detail: null }));
      window.dispatchEvent(new CustomEvent("hz:heinzels", { detail: null }));
    });
    await shows(FRITZ);
  });
});
