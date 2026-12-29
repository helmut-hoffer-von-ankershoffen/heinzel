// The one door for what changed about the Heinzels: which answer is read anew for what, how a press stands on top until
// hz has answered, and that no answer from before a change ever counts as one from after it.
import { type QueryClient, QueryClientProvider, QueryObserver, useQuery } from "@tanstack/react-query";
import { act, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import { isAsNewAs } from "@/api/numbers";
import { queryClient } from "@/app/providers";
import { sessionOptions } from "@/chat/sessionQuery";
import { BLUE, changingHeinzel, RED } from "@/test/changingHeinzel";
import { sessionId } from "@/test/heinzelPage";
import { mockApi } from "@/test/render";
import { followAnswers, type HeinzelNews, leaves, newsNumber, pressed, standsOpen, takeNews, useNow } from "./news";
import { EVERY_KIND, kindsAbout } from "./newsParts";

type Hz = ReturnType<typeof changingHeinzel>;
const OTHER = "hz-0123456789abcdef0123456789abcdef";
const news = (hz: Hz, since: number, parts?: string[]) => hz.news(since, parts) as unknown as HeinzelNews;
const soon = (ms = 30) => new Promise((done) => setTimeout(done, ms));

const stops: (() => void)[] = [];
afterEach(() => {
  for (const stop of stops.splice(0)) stop();
  vi.unstubAllGlobals();
});
/** An answer on the screen, that counts how often hz is asked for it. */
function watched(client: QueryClient, queryKey: readonly unknown[], answer: () => unknown = () => ({})) {
  const counted = { reads: 0 };
  const observer = new QueryObserver(client, {
    queryKey,
    queryFn: () => {
      counted.reads += 1;
      return answer();
    },
  });
  stops.push(observer.subscribe(() => {}));
  return counted;
}

describe("what is read anew for what was told", () => {
  /** Written down a second time, so that no line of the table can go without somebody seeing it. */
  const READS: Record<string, string[]> = {
    self: [],
    calendar: [],
    chat: ["session", "profile-proposal", "web-searches", "chat-times", "hands", "calendar-suggestions"],
    jobs: ["jobs", "job-runs", "coming", "job-model", "job-places", "task-rule"],
    asks: ["jobs"],
    changes: ["changes", "jobs"],
    own: ["own-schedule", "coming"],
    talk: ["chat-model", "inside", "room", "job-model"],
    level: ["level", "chat-model", "job-model", "room"],
    folders: ["given-folders", "things", "goes-by"],
    data: ["data-rights"],
    places: ["tool-places", "chat-tools"],
    alerts: ["alert-rights", "alerts"],
    topics: ["topics", "crew-net"],
    notes: ["notes", "note-files", "person"],
    skills: ["skills"],
    todo: ["todo"],
    mind: ["mind", "life", "nights", "goes-by"],
    made: ["artifacts", "done"],
    crew: ["topics", "crew-net", "crew-talk", "messages", "outside-agents"],
    looks: ["changes", "jobs", "topics"],
    cost: ["usage", "level"],
    settings: ["config"],
    names: [
      ...["changes", "jobs", "coming", "alerts", "topics", "notes", "artifacts", "crew-net", "crew-talk", "messages"],
      "calendar-suggestions",
    ],
  };

  it.each(Object.entries(READS))("reads for %s", (part, kinds) => {
    expect([...kindsAbout(part)].sort()).toEqual([...kinds].sort());
  });

  it("names every kind of answer for at least one part, and reads all for a part it doesn't know", () => {
    const all = new Set(Object.values(READS).flat());
    expect([...EVERY_KIND].sort()).toEqual([...all, "sessions"].sort());
    expect(kindsAbout("something-new")).toBe(EVERY_KIND);
  });

  it("reads each of them once for the Heinzel that changed, and none for another one", async () => {
    const hz = changingHeinzel();
    const client = queryClient();
    stops.push(followAnswers(client, () => {}));
    takeNews(client, { number: 1000, all: false, heinzels: [], shared: [] }, 0); // what a stream begins with
    const mine = watched(client, keys.heinzel.jobs(sessionId));
    const others = watched(client, keys.heinzel.jobs(OTHER));
    const beside = watched(client, keys.heinzel.changes(sessionId));
    const week = watched(client, keys.heinzel.coming(7));
    await waitFor(() => expect([mine, others, beside, week].map(({ reads }) => reads)).toEqual([1, 1, 1, 1]));
    await soon();
    hz.tell("jobs");
    takeNews(client, news(hz, 1000, ["jobs"]), 1000);
    takeNews(client, news(hz, 1000, ["jobs"]), 1000); // another window passed it on, too
    await soon();
    expect([mine, others, beside, week].map(({ reads }) => reads)).toEqual([2, 1, 1, 2]);
  });

  it("reads what belongs to no one Heinzel when it is told so", async () => {
    const client = queryClient();
    const notes = watched(client, keys.heinzel.notes.all);
    await waitFor(() => expect(notes.reads).toBe(1));
    await soon();
    takeNews(client, { number: 1001, all: false, heinzels: [], shared: ["notes"] }, 1000);
    await waitFor(() => expect(notes.reads).toBe(2));
  });

  it("reads the settings of hz when one was written in another browser or a terminal", async () => {
    const client = queryClient();
    const settings = watched(client, keys.system.config.show);
    await waitFor(() => expect(settings.reads).toBe(1));
    await soon();
    takeNews(client, { number: 1001, all: false, heinzels: [], shared: ["settings"] }, 1000);
    await waitFor(() => expect(settings.reads).toBe(2));
  });

  it("reads which AI answers once what it cost is counted, for that may have used up a limit", async () => {
    const hz = changingHeinzel();
    const client = queryClient();
    const level = watched(client, keys.heinzel.level(sessionId), () => ({ level: "auto", problem: null }));
    await waitFor(() => expect(level.reads).toBe(1));
    await soon();
    hz.tell("cost");
    takeNews(client, news(hz, 1000, ["cost"]), 1000);
    await waitFor(() => expect(level.reads).toBe(2));
  });

  it("reads which AI answers when the AI of all was mended, and not for a new look alone", async () => {
    const hz = changingHeinzel();
    const client = queryClient();
    takeNews(client, { number: 1000, all: false, heinzels: [], shared: [] }, 0);
    const level = watched(client, keys.heinzel.level(sessionId), () => {
      const answer = { level: "auto", provider: null, model: null, problem: "It can't start", profile_revision: 1 };
      isAsNewAs(answer, 1000);
      return answer;
    });
    await waitFor(() => expect(level.reads).toBe(1));
    await soon();
    hz.change({ appearance: BLUE });
    const dressed = news(hz, 1000, ["self", "changes", "level"]);
    takeNews(client, dressed, 1000);
    await soon();
    expect(level.reads).toBe(1);
    expect(client.getQueryData(keys.heinzel.level(sessionId))).toMatchObject({ profile_revision: 2 }); // for a press
    hz.change({ name: "Rosa" });
    takeNews(client, { ...news(hz, 1001, ["self", "changes", "level"]), shared: ["level"] }, 1001); // both in one look
    await waitFor(() => expect(level.reads).toBe(2));
  });

  it("reads no jobs and no suggestion for a new look, unless a card or what came of one draws it", async () => {
    const hz = changingHeinzel();
    const client = queryClient();
    takeNews(client, { number: 1000, all: false, heinzels: [], shared: [] }, 0);
    const answer = (more: object) => {
      const one = { session_id: sessionId, asks: [], done: [], ...more };
      isAsNewAs(one, newsNumber());
      return one;
    };
    let cards: object = {};
    const level = { level: "auto", problem: null, profile_revision: 1 };
    watched(client, keys.heinzel.level(sessionId), () => answer(level));
    const jobs = watched(client, keys.heinzel.jobs(sessionId), () => answer(cards));
    const changes = watched(client, keys.heinzel.changes(sessionId), () => answer({}));
    const suggested = watched(client, keys.heinzel.profileProposal(sessionId), () => answer({}));
    /** What is read anew for these news. */
    const readFor = async (parts: string[], look?: object) => {
      if (look) hz.change({ appearance: { ...BLUE, ...look } });
      else hz.tell(...parts);
      const all = [jobs, changes, suggested];
      const before = all.map(({ reads }) => reads);
      takeNews(client, news(hz, newsNumber(), parts), newsNumber());
      await soon();
      return all.map(({ reads }, at) => reads - (before[at] ?? 0));
    };
    await waitFor(() => expect([jobs, changes, suggested].every(({ reads }) => reads === 1)).toBe(true));
    await soon();

    const LOOK = ["self", "changes", "level"];
    expect(await readFor(LOOK, { hat: "blue" })).toEqual([0, 1, 0]);
    expect(await readFor([...LOOK, "jobs"], { hat: "red" })).toEqual([1, 1, 0]); // as hz tells an Undo of a look
    expect(await readFor(["changes", "chat"])).toEqual([1, 1, 1]); // more than a look
    for (const one of [{ asks: [{ ask_id: "ask-1" }] }, { done: [{ session_id: sessionId }] }]) {
      cards = one;
      await client.refetchQueries({ queryKey: keys.heinzel.jobs(sessionId) });
      expect(await readFor(LOOK, { hat: "asks" in one ? "teal" : "rust" })).toEqual([1, 1, 0]);
    }
  });

  it("asks for few things at once, so that a press finds a free line", async () => {
    const hz = changingHeinzel();
    const client = queryClient();
    let [out, most] = [0, 0];
    const slow = async () => {
      out += 1;
      most = Math.max(most, out);
      await soon(5);
      out -= 1;
      return {};
    };
    const kinds = [
      keys.heinzel.jobs(sessionId),
      keys.heinzel.changes(sessionId),
      keys.heinzel.ownSchedule(sessionId),
      keys.heinzel.givenFolders(sessionId),
      keys.heinzel.todo(sessionId),
      keys.heinzel.mind(sessionId),
    ].map((key) => watched(client, key, slow));
    await waitFor(() => expect(out).toBe(0));
    await soon();
    most = 0;
    hz.tell("jobs");
    takeNews(client, news(hz, 1000, ["jobs", "changes", "own", "folders", "todo", "mind"]), 1000);
    await waitFor(() => expect(kinds.every(({ reads }) => reads === 2)).toBe(true));
    expect(most).toBe(3);
  });

  it("reads its AI at once, also while the rest of a change before it is still being read", async () => {
    const hz = changingHeinzel();
    const client = queryClient();
    let busy = false;
    const held: (() => void)[] = [];
    const slow = () => (busy ? new Promise<object>((done) => held.push(() => done({}))) : {});
    const rest = [
      keys.heinzel.ownSchedule(sessionId),
      keys.heinzel.givenFolders(sessionId),
      keys.heinzel.todo(sessionId),
      keys.heinzel.mind(sessionId),
    ].map((key) => watched(client, key, slow));
    const level = watched(client, keys.heinzel.level(sessionId), () => ({ level: "auto", profile_revision: 1 }));
    await waitFor(() => expect([...rest, level].every(({ reads }) => reads === 1)).toBe(true));
    await soon();
    busy = true;
    hz.tell("own");
    takeNews(client, news(hz, 1000, ["own", "folders", "todo", "mind"]), 1000);
    await waitFor(() => expect(held).toHaveLength(3)); // no more at once: the fourth waits
    const before = level.reads;
    hz.tell("talk");
    takeNews(client, news(hz, 1001, ["talk", "level"]), 1001);
    await waitFor(() => expect(level.reads).toBe(before + 1));
    busy = false;
    for (const done of held) done();
    await waitFor(() => expect(client.isFetching()).toBe(0));
  });

  it("shows another AI with the news, while what it runs on is still being read", async () => {
    const hz = changingHeinzel();
    const client = queryClient();
    const key = keys.heinzel.level(sessionId);
    let held = false;
    const level = watched(client, key, () =>
      held ? new Promise<object>(() => {}) : { level: "auto", provider: null, model: null, profile_revision: 1 },
    );
    await waitFor(() => expect(level.reads).toBe(1));
    await soon();
    held = true; // hz has much to do
    const told = (number: number, chosen: string, profile_revision: number) => {
      const one = news(hz, number, ["self", "changes", "level"]);
      const intelligence = { level: chosen, provider: null, model: null };
      const heinzels = one.heinzels?.map((each) => ({ ...each, profile_revision, intelligence }));
      return { ...one, heinzels } as typeof one;
    };
    hz.tell("level");
    takeNews(client, told(1000, "high", 3), 1000);
    expect(client.getQueryData(key)).toMatchObject({ level: "high", profile_revision: 3 });
    await waitFor(() => expect(level.reads).toBe(2)); // and it is read all the same
    takeNews(client, told(1001, "low", 2), 1001); // news from before it come late
    expect(client.getQueryData(key)).toMatchObject({ level: "high", profile_revision: 3 });
  });

  it("reads what another AI runs on, also when its row came before the word of it", async () => {
    const hz = changingHeinzel();
    const client = queryClient();
    takeNews(client, { number: 1000, all: false, heinzels: [], shared: [] }, 0);
    const key = keys.heinzel.level(sessionId);
    let set = false;
    const level = watched(client, key, () => {
      const answer = {
        ...{ level: set ? "high" : "auto", provider: null, model: null, profile_revision: set ? 2 : 1 },
        problem: set ? null : "It can't start",
      };
      isAsNewAs(answer, set ? 1002 : 1000);
      return answer;
    });
    await waitFor(() => expect(level.reads).toBe(1));
    await soon();
    const told = (number: number, parts: string[]) => {
      const one = news(hz, number, parts);
      const intelligence = { level: "high", provider: null, model: null };
      const heinzels = one.heinzels?.map((each) => ({ ...each, profile_revision: 2, intelligence }));
      return { ...one, heinzels } as typeof one;
    };
    set = true;
    hz.tell("chat");
    takeNews(client, told(1000, ["self", "chat"]), 1000); // the row is newer than the word: it has the new AI already
    hz.tell("level");
    takeNews(client, told(1001, ["self", "changes", "level"]), 1001);
    await waitFor(() => expect(client.getQueryData(key)).toMatchObject({ level: "high", problem: null }));
  });

  it("reads all once more when hz can't say what was missed", async () => {
    const client = queryClient();
    const all = [keys.heinzel.sessions, keys.heinzel.jobs(OTHER), keys.heinzel.skills.all].map((key) =>
      watched(client, key),
    );
    await waitFor(() => expect(all.every(({ reads }) => reads === 1)).toBe(true));
    await soon();
    takeNews(client, { number: 5, all: true, heinzels: [], shared: [] }, 1000); // hz lost its numbers
    await waitFor(() => expect(all.every(({ reads }) => reads === 2)).toBe(true));
    expect(newsNumber()).toBe(5);
  });
});

describe("an answer from before a change", () => {
  /** hz, whose answer about the jobs can be held back. */
  function held() {
    const hz = changingHeinzel();
    const waiting: (() => void)[] = [];
    let hold = true;
    let reads = 0;
    mockApi(
      {
        ...hz.answers,
        "/api/heinzel/jobs": async () => {
          reads += 1;
          const role = hz.session().name;
          if (hold) await new Promise<void>((done) => waiting.push(done));
          return { session_id: sessionId, role };
        },
      },
      hz.number,
    );
    const client = queryClient();
    stops.push(followAnswers(client, () => {}));
    const read = () =>
      unwrap(api.GET("/heinzel/jobs", { params: { query: { session_id: sessionId } } })) as Promise<{ role: string }>;
    const observer = new QueryObserver(client, { queryKey: keys.heinzel.jobs(sessionId), queryFn: read });
    stops.push(observer.subscribe(() => {}));
    return {
      hz,
      client,
      says: () => observer.getCurrentResult().data?.role,
      reads: () => reads,
      letGo: () => {
        hold = false;
        for (const go of waiting.splice(0)) go();
      },
    };
  }

  it("is asked for again when it was the very first one, for nothing is there that could stay", async () => {
    const { hz, client, says, reads, letGo } = held();
    await waitFor(() => expect(reads()).toBe(1));
    hz.change({ name: "Fritz" });
    takeNews(client, news(hz, 1000, ["jobs"]), 1000);
    letGo();
    await waitFor(() => expect(says()).toBe("Fritz"));
    await soon();
    expect(reads()).toBe(2);
  });

  it("is asked for again when the first news come from another window, and the change was right before them", async () => {
    const { hz, client, says, letGo } = held();
    await waitFor(() => expect(newsNumber()).toBe(0));
    hz.change({ name: "Fritz" }); // told to the others; this window was not there yet
    takeNews(client, { number: 1002, all: false, heinzels: [], shared: [] }, 1001);
    letGo();
    await waitFor(() => expect(says()).toBe("Fritz"));
  });

  it("never goes over what a press has answered since", async () => {
    const { hz, client, says, letGo } = held();
    letGo();
    await waitFor(() => expect(says()).toBe("Helmi"));
    const old = (await unwrap(api.GET("/heinzel/jobs", { params: { query: { session_id: sessionId } } }))) as never;
    hz.change({ name: "Fritz" });
    const answer = (await unwrap(api.GET("/heinzel/jobs", { params: { query: { session_id: sessionId } } }))) as never;
    client.setQueryData(keys.heinzel.jobs(sessionId), answer);
    client.setQueryData(keys.heinzel.jobs(sessionId), old); // it was out all the while
    expect(says()).toBe("Fritz");
  });
});

/** A card from before the change, which has only what was written on it then. */
function Card() {
  const { name, look, state } = useNow(sessionId, { name: "Helmi", look: RED });
  return <p data-testid="card">{`${name} ${look?.hat} ${state ?? "-"}`}</p>;
}
function Page() {
  const { data } = useQuery(sessionOptions(sessionId));
  return <p data-testid="page">{`${data?.name} ${data?.appearance?.hat}`}</p>;
}
const says = (where: string) => screen.getByTestId(where).textContent;
/** On both, and there it stays. */
async function shows(both: [string, string]) {
  await waitFor(() => expect([says("card"), says("page")]).toEqual(both), { timeout: 500 });
  await act(() => soon());
  expect([says("card"), says("page")]).toEqual(both);
}
async function open(hz: Hz) {
  mockApi(hz.answers, hz.number);
  const client = queryClient();
  render(
    <QueryClientProvider client={client}>
      <Card />
      <Page />
    </QueryClientProvider>,
  );
  await waitFor(() => expect(says("page")).toBe("Helmi red"));
  return client;
}

describe("how a Heinzel stands now", () => {
  it("is drawn from the news on a card that has only its own words, and on its page, without a read", async () => {
    const hz = changingHeinzel();
    const client = await open(hz);
    hz.change({ name: "Fritz", appearance: BLUE });
    act(() => takeNews(client, news(hz, 1000), 1000));
    await shows(["Fritz blue awake", "Fritz blue"]);
  });

  it("shows a press at once, and what stood there before when hz refuses", async () => {
    const hz = changingHeinzel();
    const client = await open(hz);
    let over = () => {};
    act(() => {
      over = pressed(client, sessionId, { appearance: BLUE });
    });
    await shows(["Helmi blue awake", "Helmi blue"]);
    act(() => over());
    await shows(["Helmi red awake", "Helmi red"]);
  });

  it("keeps the last of several quick presses on top while the news of the first ones come", async () => {
    const hz = changingHeinzel();
    const client = await open(hz);
    const overs: (() => void)[] = [];
    for (const hat of ["green", "blue"] as const)
      act(() => void overs.push(pressed(client, sessionId, { appearance: { ...RED, hat } })));
    hz.change({ appearance: { ...RED, hat: "green" } });
    act(() => {
      takeNews(client, news(hz, 1000), 1000);
      overs[0]?.();
    });
    await shows(["Helmi blue awake", "Helmi blue"]);
    hz.change({ appearance: BLUE });
    act(() => {
      takeNews(client, news(hz, 1001), 1001);
      overs[1]?.();
    });
    await shows(["Helmi blue awake", "Helmi blue"]);
  });

  it("does not go back for news that are older than what is known", async () => {
    const hz = changingHeinzel();
    const client = await open(hz);
    const old = news(hz, 0);
    hz.change({ name: "Fritz", appearance: BLUE });
    act(() => takeNews(client, news(hz, 1000), 1000));
    act(() => takeNews(client, old, 1000));
    await shows(["Fritz blue awake", "Fritz blue"]);
  });
});

describe("a Heinzel deleted for good", () => {
  const goneNow: HeinzelNews = { number: 1001, all: false, heinzels: [], gone: [sessionId], shared: [] };
  /** Its page and the list, in an hz that no longer knows it. */
  async function deleted(before: (client: QueryClient) => void = () => {}) {
    const hz = changingHeinzel();
    let there = true;
    const list = hz.answers["/api/heinzel/sessions"];
    const one = hz.answers["/api/heinzel/session"];
    const answers = {
      ...hz.answers,
      "/api/heinzel/sessions": list,
      "/api/heinzel/session": (request: Request) =>
        there
          ? typeof one === "function"
            ? one(request)
            : one
          : new Response(JSON.stringify({ error: "No such personal Heinzel" }), { status: 404 }),
    };
    mockApi(answers as Parameters<typeof mockApi>[0], hz.number);
    const client = queryClient();
    const row = hz.row();
    watched(client, keys.heinzel.sessions, () => ({ sessions: [row, { ...row, session_id: OTHER }] }));
    const notes = watched(client, keys.heinzel.notes.all);
    render(
      <QueryClientProvider client={client}>
        <Page />
      </QueryClientProvider>,
    );
    await waitFor(() => expect(says("page")).toBe("Helmi red"));
    await act(() => soon());
    before(client);
    there = false;
    act(() => takeNews(client, goneNow, 1000));
    await act(() => soon());
    const listed = () =>
      client
        .getQueryData<{ sessions: { session_id: string }[] }>(keys.heinzel.sessions)
        ?.sessions.map((r) => r.session_id);
    return { client, notes, listed };
  }

  it("leaves every list and its page at once, and no answer from before brings it back", async () => {
    const { client, notes, listed } = await deleted();
    expect(listed()).toEqual([OTHER]);
    expect(says("page")).toBe("undefined undefined");
    expect(notes.reads).toBe(2); // its name stands among the notes
    await act(() => client.refetchQueries({ queryKey: keys.heinzel.sessions })); // still answered with both
    expect(listed()).toEqual([OTHER]);
  });

  it("stays on the page that asks about it until the person has read what came of it", async () => {
    let end = () => {};
    const { listed } = await deleted((client) => {
      end = leaves(client, sessionId);
    });
    expect(listed()).toEqual([OTHER]);
    expect(says("page")).toBe("Helmi red");
    act(() => end());
    await waitFor(() => expect(says("page")).toBe("undefined undefined"));
  });
});

describe("a card that asks", () => {
  const ASK = "ask-1";
  const told = (number: number, asks: string[] | null) =>
    ({
      number,
      all: false,
      shared: [],
      heinzels: [
        {
          number,
          parts: ["asks"],
          asks,
          now: { session_id: sessionId, name: "Helmi", state: "awake", last_seq: number },
          profile_revision: 1,
          intelligence: {},
        },
      ],
    }) as unknown as HeinzelNews;

  it("closes as soon as news that can know it have it no more", () => {
    const client = queryClient();
    expect(standsOpen(sessionId, ASK)).toBe(true);
    takeNews(client, told(1001, [ASK]), 1000);
    expect(standsOpen(sessionId, ASK)).toBe(true);
    takeNews(client, told(1002, []), 1001);
    expect(standsOpen(sessionId, ASK)).toBe(false);
  });

  it("stays open for news from before it was there, and for one who may not read the questions", () => {
    const client = queryClient();
    takeNews(client, told(1001, []), 1000);
    expect(standsOpen(sessionId, ASK)).toBe(true); // the card came with an answer after them
    takeNews(client, told(1002, null), 1001);
    expect(standsOpen(sessionId, ASK)).toBe(true);
  });
});
