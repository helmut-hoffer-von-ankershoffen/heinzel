// Who a Heinzel is, in "Customize": its look and its name are saved at once and can be taken back; what it helps with is a
// sentence one can change.
import { onlineManager, useQuery } from "@tanstack/react-query";
import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createRef, useEffect, useState } from "react";
import { flushSync } from "react-dom";
import { describe, expect, it } from "vitest";
import { api, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import { useHeinzelLevel, useHeinzelSessions, useSetHeinzelLevel } from "@/api/queries";
import { reloadHeld } from "@/features/runtime/updates/work";
import type { HeinzelJobs } from "@/heinzel/jobs/types";
import type { HeinzelMood } from "@/heinzel/mood";
import { renderPage, sessionId, snapshot } from "@/test/heinzelPage";
import { heinzelJobs, view } from "@/test/jobs";
import { expectAccessible, mockApi } from "@/test/render";
import { Head } from "./Head";

type Sent = {
  name: string;
  appearance: Record<string, unknown>;
  parts: string[];
  expected_revision: number;
  request_id: string;
};

const heading = createRef<HTMLHeadingElement>();

/** As the page does it: what hz answers to a change is what is shown next. */
function Page({ first, jobs, mood }: { first: typeof snapshot; jobs: HeinzelJobs; mood: HeinzelMood | null }) {
  const { data } = useQuery({
    queryKey: keys.heinzel.session(sessionId),
    queryFn: () => unwrap(api.GET("/heinzel/session", { params: { query: { session_id: sessionId } } })),
    initialData: first,
    staleTime: Number.POSITIVE_INFINITY,
  });
  return <Head snapshot={data} jobs={jobs} activity={undefined} mood={mood} heading={heading} />;
}

function LaggingPage({ bind }: { bind: (deliver: (next: typeof snapshot) => void) => void }) {
  const [current, setCurrent] = useState(snapshot);
  useEffect(() => bind(setCurrent), [bind]);
  return <Head snapshot={current} jobs={undefined} activity={undefined} mood={null} heading={heading} />;
}

const happy: HeinzelMood = { mood: "happy", by_facts: "happy", facts: [], said: "", why: "" };
/** What a look is made of for hz; it refuses anything else (`HeinzelAppearance`, `extra="forbid"`). */
const FIELDS = "accessories age beard boots build hair hair_style hat hat_kind pattern shirt trousers".split(" ");
/** hz's record of one Heinzel: it takes a change as the real one does, of known fields and only the parts it names. */
function oneHeinzel(state = "awake") {
  const hz = {
    now: { ...snapshot, state } as typeof snapshot,
    /** Somebody else changes it: the chat, another window. */
    elsewhere: (look: object) => {
      hz.now = { ...hz.now, appearance: { ...hz.now.appearance, ...look } } as typeof snapshot;
      hz.now.profile_revision += 1;
      hz.now.last_seq += 1;
    },
    save: ({ name, appearance, parts }: Sent) => {
      const strange = Object.keys(appearance).filter((field) => !FIELDS.includes(field));
      if (strange.length)
        return { status: 422, body: { detail: strange.map(() => ({ msg: "Extra inputs are not permitted" })) } };
      const worn = parts.filter((part) => part !== "name").map((part) => [part, appearance[part]]);
      hz.now = {
        ...hz.now,
        name: parts.includes("name") ? name : hz.now.name,
        appearance: { ...hz.now.appearance, ...Object.fromEntries(worn) },
        profile_revision: hz.now.profile_revision + 1,
        last_seq: hz.now.last_seq + 1,
      } as typeof snapshot;
      return hz.now;
    },
  };
  return hz;
}

/** `answer`: what hz says to a change instead of saving it; `read`: when a read is answered; `mood`: how the Heinzel is. */
function shown({
  role = "My day.",
  jobs = [view()],
  state = "awake",
  mood = null as HeinzelMood | null,
  answer = undefined as ((sent: Sent, hz: ReturnType<typeof oneHeinzel>) => unknown) | undefined,
  read = undefined as ((now: typeof snapshot) => unknown) | undefined,
  beside = null as React.ReactNode,
  tags = [] as string[],
} = {}) {
  const profiles: Sent[] = [];
  const roles: { role: string }[] = [];
  const hz = oneHeinzel(state);
  const now = heinzelJobs({ session_id: sessionId, role, jobs });
  const { calls } = mockApi({
    "/api/heinzel/session": () => (read ? read(hz.now) : hz.now),
    "/api/heinzel/sessions": () => ({ sessions: [hz.now] }),
    "/api/heinzel/level": () => ({ session_id: sessionId, level: "auto", profile_revision: hz.now.profile_revision }),
    "/api/heinzel/set-level": () => {
      hz.now = { ...hz.now, profile_revision: hz.now.profile_revision + 1 };
      return { session_id: sessionId, level: "high", profile_revision: hz.now.profile_revision };
    },
    "/api/heinzel/jobs": now,
    "/api/heinzel/note": { row: { mark: { strangers: false }, tags }, sections: [], links_to: [] },
    "/api/heinzel/latest-profile-proposal": null,
    "/api/heinzel/profile": async (request: Request) => {
      const body = (await request.clone().json()) as Sent;
      profiles.push(body);
      return answer ? await answer(body, hz) : hz.save(body);
    },
    "/api/heinzel/set-role": async (request: Request) => {
      roles.push(await request.clone().json());
      return now;
    },
  });
  const page = renderPage(
    <>
      <Page first={hz.now} jobs={now} mood={mood} />
      {beside}
    </>,
  );
  return { profiles, roles, hz, calls, ...page };
}

const user = userEvent.setup();
/** Open the look editor and give back how to press a value in it, at a part. */
async function editor() {
  await user.click(screen.getByRole("button", { name: "Change the look" }));
  const panel = within(screen.getByRole("region", { name: "Change the look" }));
  const parts = within(panel.getByRole("radiogroup", { name: "What to change" }));
  return {
    panel,
    press: async (part: string, value: string, role = "radio") => {
      await user.click(parts.getByRole("radio", { name: part }));
      const values = panel.getAllByRole(role, { name: value });
      await user.click(values.at(-1) as HTMLElement);
    },
  };
}

describe("who a Heinzel is", () => {
  it("shows its tags, each of which opens the notes that have it, and no empty list without one", async () => {
    const { container, router, unmount } = shown({ tags: ["garden", "early riser"] });
    const list = await screen.findByRole("list", { name: `The tags of ${snapshot.name}` });
    expect(
      within(list)
        .getAllByRole("button")
        .map(({ textContent }) => textContent),
    ).toEqual(["#garden", "#early riser"]);
    await expectAccessible(container);
    await userEvent.click(within(list).getByRole("button", { name: "#early riser" }));
    const { pathname, search } = router.state.location;
    expect(`${pathname}${search}`).toBe("/heinzel/notes?tag=early%20riser");
    unmount();
    const { calls, client } = shown();
    await waitFor(() => expect(calls.some((one) => one.url.includes("/heinzel/note"))).toBe(true));
    await waitFor(() => expect(client.isFetching()).toBe(0)); // its tags are read by now
    expect(screen.queryByRole("list", { name: /tags/ })).toBeNull();
  });
  it("changes a colour at the picture at once, and takes it back", async () => {
    const user = userEvent.setup();
    const { profiles, container } = shown();
    await user.click(screen.getByRole("button", { name: "Change the look" }));
    const panel = within(screen.getByRole("region", { name: "Change the look" }));
    await expectAccessible(container);
    await user.click(panel.getByRole("radio", { name: "Teal" }));
    await waitFor(() => expect(profiles).toHaveLength(1));
    expect(profiles[0]).toMatchObject({ appearance: { hat: "teal" }, parts: ["hat"] });
    await user.click(await screen.findByRole("button", { name: "Undo" }));
    await waitFor(() => expect(profiles).toHaveLength(2));
    expect(profiles[1]?.appearance.hat ?? null).toBeNull();
    expect(profiles[1]?.parts).toEqual(["hat"]);
    await user.click(panel.getByRole("button", { name: "Done" }));
    expect(screen.getByRole("button", { name: "Change the look" })).toHaveFocus();
  });

  it("opens the choices of the part of the picture that is pressed", async () => {
    const user = userEvent.setup();
    shown();
    await user.click(screen.getByRole("button", { name: "Change the look" }));
    await user.click(screen.getByRole("radio", { name: "Change the beard" }));
    expect(screen.getByRole("radiogroup", { name: "Beard" })).toBeVisible();
  });

  it("gives it another name, and none without letters", async () => {
    const user = userEvent.setup();
    const { profiles } = shown();
    await user.click(screen.getByRole("button", { name: "Change the name" }));
    await user.clear(screen.getByRole("textbox", { name: "Name" }));
    await user.keyboard("{Enter}");
    expect(profiles).toHaveLength(0);
    await user.type(screen.getByRole("textbox", { name: "Name" }), "Otto{Enter}");
    await waitFor(() => expect(profiles).toHaveLength(1));
    expect(profiles[0]).toMatchObject({ name: "Otto" });
    expect(await screen.findByRole("heading", { name: "Otto" })).toHaveFocus();
  });

  it("says that a change was not saved", async () => {
    const user = userEvent.setup();
    shown({ answer: () => ({ status: 400, body: { error: "A name stands for one Heinzel" } }) });
    await user.click(screen.getByRole("button", { name: "Change the name" }));
    await user.type(screen.getByRole("textbox", { name: "Name" }), "Otto{Enter}");
    expect(await screen.findByRole("alert")).toHaveTextContent("Not saved.");
    expect(screen.getByRole("heading", { level: 2 })).toHaveTextContent("Helmi");
  });

  it("changes what it helps with", async () => {
    const user = userEvent.setup();
    const { roles } = shown();
    expect(screen.getByText("my day.", { exact: false })).toHaveTextContent("Helps with my day.");
    await user.click(screen.getByRole("button", { name: "Change what Helmi helps with" }));
    const field = screen.getByRole("textbox", { name: "Helps with" });
    await user.clear(field);
    await user.type(field, "The garden{Enter}");
    await waitFor(() => expect(roles).toHaveLength(1));
    expect(roles[0]).toMatchObject({ role: "The garden", saw: "My day." });
  });

  it("asks a new one's person for nothing", () => {
    shown({ role: "", jobs: [] });
    expect(screen.queryByRole("button", { name: /helps with/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Helmi" })).toBeVisible();
  });
});

/** The chat's choice of how hard it thinks, beside the page. */
function Harder() {
  const { data } = useHeinzelLevel(sessionId);
  const save = useSetHeinzelLevel(sessionId);
  if (!data) return null;
  return (
    <button type="button" onClick={() => save.mutate({ level: "high" })}>
      Harder {save.isError && "refused"}
    </button>
  );
}

/** What the other figures of the window draw: from the Heinzel's own answer and from the list. */
function Everywhere() {
  const own = useQuery({ queryKey: keys.heinzel.session(sessionId), enabled: false }).data as typeof snapshot;
  const row = useHeinzelSessions().data?.sessions?.[0];
  return <p data-testid="everywhere">{`${own?.appearance?.hat}, ${row?.appearance?.hat}`}</p>;
}

describe("saving a look", () => {
  /** One value of every part, by the field it is saved in. */
  const EVERY = [
    ["Hat", "Teal", "hat", "teal"],
    ["Hat", "Straw hat", "hat_kind", "straw"],
    ["Hair", "Curls", "hair_style", "curls"],
    ["Hair", "Blond", "hair", "blond"],
    ["Beard", "Long", "beard", "long"],
    ["Shirt", "Rose", "shirt", "rose"],
    ["Shirt", "Dots", "pattern", "dots"],
    ["Trousers", "Black", "trousers", "black"],
    ["Boots", "Red", "boots", "red"],
    ["Figure", "Round", "build", "round"],
    ["Age", "Old", "age", "old"],
  ] as const;

  it("saves every part of one that shows a mood, and the mood is only drawn", async () => {
    const { profiles, hz, container } = shown({ mood: happy });
    expect(container.querySelector("svg[data-mood]")).toHaveAttribute("data-mood", "happy");
    const { panel, press } = await editor();
    for (const [part, value, field, saved] of EVERY) {
      await press(part, value);
      await waitFor(() => expect(hz.now.appearance).toMatchObject({ [field]: saved }));
    }
    await press("Extras", "Scarf", "checkbox");
    await waitFor(() => expect(hz.now.appearance?.accessories).toEqual(["scarf"]));
    await user.click(panel.getByRole("button", { name: "Surprise me" }));
    await waitFor(() => expect(hz.now.profile_revision).toBe(EVERY.length + 3));
    expect(profiles).toHaveLength(EVERY.length + 2);
    for (const { appearance } of profiles) expect(Object.keys(appearance)).not.toContain("mood");
    expect(screen.queryByRole("alert")).toBeNull();
    expect(await screen.findByText("Saved")).toBeVisible();
    expect(container.querySelector("svg[data-mood]")).toHaveAttribute("data-mood", "happy");
  });

  /** An hz that answers each press only when it is told to. */
  const slow = () => {
    const waits: (() => void)[] = [];
    const page = shown({
      answer: async (sent, hz) => {
        await new Promise<void>((go) => waits.push(go));
        return hz.save(sent);
      },
      beside: <Everywhere />,
    });
    const go = async (count: number) => {
      await waitFor(() => expect(waits).toHaveLength(count));
      await act(async () => waits.at(-1)?.());
    };
    return { ...page, waits, go };
  };

  it("shows the last of many quick presses at once in every figure, and sends no more than it has to", async () => {
    const { profiles, hz, go } = slow();
    const { panel } = await editor();
    const hats = ["Teal", "Blue", "Rust", "Green", "Purple", "Teal", "Blue", "Rust", "Green", "Purple"];
    for (const hat of hats) {
      await user.click(panel.getByRole("radio", { name: hat }));
      expect(await screen.findByTestId("everywhere")).toHaveTextContent(`${hat.toLowerCase()}, ${hat.toLowerCase()}`);
    }
    for (const count of [1, 2]) {
      expect(panel.getByRole("radio", { name: "Purple" })).toBeChecked();
      await go(count);
      expect(screen.getByTestId("everywhere")).toHaveTextContent("purple, purple");
    }
    expect(await screen.findByText("Saved")).toBeVisible();
    expect(profiles.map(({ appearance }) => appearance.hat)).toEqual(["teal", "purple"]);
    expect(hz.now.appearance?.hat).toBe("purple");
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("keeps all three Undo presses while the first save is still on the wire", async () => {
    const { hz, profiles, go } = slow();
    const { panel } = await editor();
    for (const hat of ["Rust", "Blue", "Green", "Ochre", "Rust", "Grey", "Teal", "Blue", "Green", "Purple"]) {
      await user.click(panel.getByRole("radio", { name: hat }));
    }
    await go(1);
    await go(2);
    expect(await screen.findByText("Saved")).toBeVisible();
    const undo = screen.getByRole("button", { name: "Undo" });
    for (const hat of ["green", "blue", "teal"]) {
      await user.click(undo);
      expect(screen.getByTestId("everywhere")).toHaveTextContent(`${hat}, ${hat}`);
    }
    await go(3);
    expect(screen.getByTestId("everywhere")).toHaveTextContent("teal, teal");
    await go(4);
    expect(await screen.findByText("Back as it was")).toBeVisible();
    expect(profiles.map(({ appearance }) => appearance.hat)).toEqual(["rust", "purple", "green", "teal"]);
    expect(hz.now.appearance?.hat).toBe("teal");
  });

  it("remembers a quick return to the original hat even before any change has been drawn", async () => {
    const { hz } = shown();
    const { panel } = await editor();
    await user.click(panel.getByRole("radio", { name: "Teal" }));
    expect(await screen.findByText("Saved")).toBeVisible();
    act(() => {
      for (const name of ["Blue", "Teal", "Rust"]) panel.getByRole("radio", { name }).click();
    });
    await waitFor(() => expect(hz.now.appearance?.hat).toBe("rust"));
    for (const hat of ["teal", "blue", "teal"]) {
      await user.click(screen.getByRole("button", { name: "Undo" }));
      await waitFor(() => expect(hz.now.appearance?.hat).toBe(hat));
    }
  });

  it.each([true, false])("takes back each age after quick presses (first one seen: %s)", async (seen) => {
    const { hz } = shown();
    const { panel } = await editor();
    await user.click(panel.getByRole("radio", { name: "Age" }));
    const radio = (name: string) => panel.getByRole("radio", { name });
    if (seen) {
      await user.click(radio("Baby"));
      expect(await screen.findByText("Saved")).toBeVisible();
      for (const age of ["Young", "Old"]) act(() => radio(age).click());
    } else {
      act(() => {
        for (const age of ["Baby", "Young", "Old"]) radio(age).click();
      });
    }
    await user.click(panel.getByRole("radio", { name: "Beard" }));
    expect(await screen.findByText("Saved")).toBeVisible();
    expect(hz.now.appearance?.age).toBe("old");
    for (const age of ["young", "baby", "grown"]) {
      await user.click(screen.getByRole("button", { name: "Undo" }));
      await waitFor(() => expect(hz.now.appearance?.age).toBe(age));
    }
    expect(screen.queryByRole("button", { name: "Undo" })).toBeNull();
  });

  async function blueWithLaggingPage(refuseGreen = false) {
    const hz = oneHeinzel();
    let answerBlue: () => void = () => {};
    const blue = new Promise<void>((ready) => {
      answerBlue = ready;
    });
    mockApi({
      "/api/heinzel/profile": async (request: Request) => {
        const body = (await request.json()) as Sent;
        if (body.appearance.hat === "blue") await blue;
        if (refuseGreen && body.appearance.hat === "green") return { status: 400, body: { error: "Refused" } };
        return hz.save(body);
      },
    });
    let deliver: (next: typeof snapshot) => void = () => {};
    const { container } = renderPage(
      <LaggingPage
        bind={(send) => {
          deliver = send;
        }}
      />,
    );
    const { panel } = await editor();
    const radio = (name: string) => panel.getByRole("radio", { name });
    const figure = () => container.querySelector('svg[data-view="full"]');
    await user.click(radio("Rust"));
    await waitFor(() => expect(hz.now.appearance?.hat).toBe("rust"));
    act(() => deliver(hz.now));
    await user.click(radio("Blue"));
    expect(radio("Blue")).toBeChecked();
    await act(async () => answerBlue());
    await waitFor(() => expect(reloadHeld()).toBe(false));
    expect(hz.now.appearance?.hat).toBe("blue");
    expect(figure()).toHaveAttribute("data-hat", "blue");
    expect(radio("Blue")).toBeChecked();
    return { hz, deliver, radio, figure };
  }

  it("keeps the saved blue hat and Undo while the page still has the rust one", async () => {
    const { hz, deliver, figure } = await blueWithLaggingPage();
    await user.click(screen.getByRole("button", { name: "Undo" }));
    await waitFor(() => expect(hz.now.appearance?.hat).toBe("rust"));
    hz.elsewhere({ hat: "green" });
    act(() => deliver(hz.now));
    expect(figure()).toHaveAttribute("data-hat", "green");
    expect(screen.queryByRole("button", { name: "Undo" })).toBeNull();
  });

  it("keeps last acknowledged blue after a later rejected change", async () => {
    const { hz, deliver, radio, figure } = await blueWithLaggingPage(true);
    await user.click(radio("Green"));
    await screen.findByRole("alert");
    expect(hz.now.appearance?.hat).toBe("blue");
    expect(figure()).toHaveAttribute("data-hat", "blue");
    expect(radio("Blue")).toBeChecked();
    const other = { ...snapshot, session_id: "another-session", name: "Ada" };
    act(() => deliver(other));
    expect(screen.getByRole("heading", { name: "Ada" })).toBeVisible();
    expect(screen.queryByRole("alert")).toBeNull();
    expect(figure()).not.toHaveAttribute("data-hat", "blue");
  });

  it("keeps Young in Undo when the older Baby snapshot arrives before the next press", async () => {
    let resolve: () => void = () => {};
    const promise = new Promise<void>((ready) => {
      resolve = ready;
    });
    const hz = oneHeinzel();
    mockApi({
      "/api/heinzel/profile": async (request: Request) => {
        const body = (await request.json()) as Sent;
        await promise;
        return hz.save(body);
      },
    });
    let deliver: (next: typeof snapshot) => void = () => {};
    const { container } = renderPage(
      <LaggingPage
        bind={(send) => {
          deliver = send;
        }}
      />,
    );
    const { panel } = await editor();
    await user.click(panel.getByRole("radio", { name: "Age" }));
    const radio = (name: string) => panel.getByRole("radio", { name });
    try {
      await user.click(radio("Baby"));
      act(() => {
        radio("Young").click();
        flushSync(() =>
          deliver({
            ...snapshot,
            appearance: {
              ...snapshot.appearance,
              build: snapshot.appearance?.build ?? "regular",
              age: "baby",
              shirt: "rose",
            },
            profile_revision: 2,
          }),
        );
        radio("Old").click();
      });
      await user.click(panel.getByRole("radio", { name: "Beard" }));
      await user.click(screen.getByRole("button", { name: "Undo" }));
      const figure = () => container.querySelector('svg[data-view="full"]');
      expect(figure()).toHaveAttribute("data-age", "young");
      expect(figure()).toHaveAttribute("data-shirt", "rose");
      resolve();
      await waitFor(() => {
        expect(hz.now.appearance?.age).toBe("young");
        expect(reloadHeld()).toBe(false);
      });
      await act(async () => {
        hz.elsewhere({ age: "old", shirt: "rose" });
        deliver(hz.now);
      });
      expect(figure()).toHaveAttribute("data-age", "old");
      expect(screen.queryByRole("button", { name: "Undo" })).toBeNull();
    } finally {
      await act(async () => resolve());
    }
  });

  it("says that it is saving when hz takes longer than a second", async () => {
    const { go } = slow();
    const { panel } = await editor();
    await user.click(panel.getByRole("radio", { name: "Teal" }));
    expect(screen.queryByText("Saving…")).toBeNull();
    expect(await screen.findByText("Saving…", {}, { timeout: 3000 })).toBeVisible();
    await go(1);
    expect(await screen.findByText("Saved")).toBeVisible();
    expect(screen.queryByText("Saving…")).toBeNull();
  });

  it.each(["saved", "refused"])(
    "keeps the window until hz has answered every press, also once the page is gone: %s",
    async (end) => {
      const waits: (() => void)[] = [];
      const { profiles, unmount } = shown({
        answer: async (sent, hz) => {
          await new Promise<void>((go) => waits.push(go));
          return end === "saved"
            ? hz.save(sent)
            : { status: 400, body: { error: "This Heinzel is busy with an update" } };
        },
      });
      const leaves = () => window.dispatchEvent(new Event("beforeunload", { cancelable: true }));
      const { panel } = await editor();
      expect([leaves(), reloadHeld()]).toEqual([true, false]);
      for (const hat of ["Teal", "Blue"]) await user.click(panel.getByRole("radio", { name: hat }));
      unmount();
      for (const sent of [1, 2]) {
        await waitFor(() => expect(waits).toHaveLength(sent));
        expect([leaves(), reloadHeld()]).toEqual([false, true]);
        waits.at(-1)?.();
      }
      await waitFor(() => expect([leaves(), reloadHeld()]).toEqual([true, false]));
      expect(profiles).toHaveLength(2);
    },
  );

  it("goes over what this window saved itself, whatever the page has read by then", async () => {
    const { hz, client } = shown();
    const { panel } = await editor();
    const before = hz.now;
    await user.click(panel.getByRole("radio", { name: "Teal" }));
    await waitFor(() => expect(hz.now.profile_revision).toBe(2));
    expect(await screen.findByText("Saved")).toBeVisible();
    // A read that began before the save, and came after it.
    act(() => client.setQueryData(keys.heinzel.session(sessionId), before));
    await user.click(panel.getByRole("radio", { name: "Blue" }));
    await waitFor(() => expect(hz.now.appearance?.hat).toBe("blue"));
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("does not take a level chosen in this window for a change from elsewhere, nor a look for the level", async () => {
    const { hz } = shown({ beside: <Harder /> });
    const harder = await screen.findByRole("button", { name: /Harder/ });
    const { panel } = await editor();
    await user.click(harder);
    await user.click(panel.getByRole("radio", { name: "Teal" }));
    await user.click(harder);
    await user.click(panel.getByRole("radio", { name: "Blue" }));
    await waitFor(() => expect(hz.now.profile_revision).toBe(5));
    expect(hz.now.appearance?.hat).toBe("blue");
    expect(harder).not.toHaveTextContent("refused");
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("saves a level and the look after it while the browser has no net: hz is on this computer", async () => {
    const { hz } = shown({ beside: <Harder /> });
    const harder = await screen.findByRole("button", { name: /Harder/ });
    const { panel } = await editor();
    onlineManager.setOnline(false);
    try {
      await user.click(harder);
      await user.click(panel.getByRole("radio", { name: "Teal" }));
      await waitFor(() => expect(hz.now.profile_revision).toBe(3));
      expect(hz.now.appearance?.hat).toBe("teal");
    } finally {
      onlineManager.setOnline(true);
    }
  });

  it("keeps the new look when a read that began before the save is answered after it", async () => {
    const late: (() => void)[] = [];
    const { client } = shown({
      // The first read is held, with what hz had when it was asked; the ones after it are answered at once.
      read: (now) => (late.length ? now : new Promise((go) => late.push(() => go(now)))),
    });
    const { panel } = await editor();
    act(() => void client.invalidateQueries({ queryKey: keys.heinzel.session(sessionId) }));
    await waitFor(() => expect(late).toHaveLength(1));
    await user.click(panel.getByRole("radio", { name: "Teal" }));
    expect(await screen.findByText("Saved")).toBeVisible();
    late[0]?.();
    await waitFor(() => expect(client.isFetching()).toBe(0));
    // The held answer has had its time to arrive.
    await act(() => new Promise((go) => setTimeout(go, 50)));
    expect(panel.getByRole("radio", { name: "Teal" })).toBeChecked();
  });

  it("asks again when an answer was lost, as the same request", async () => {
    const { profiles, hz } = shown({
      answer: (sent, hz) => {
        if (profiles.length > 1) return hz.now;
        hz.save(sent);
        throw new TypeError("Failed to fetch");
      },
    });
    const { panel } = await editor();
    await user.click(panel.getByRole("radio", { name: "Teal" }));
    expect(await screen.findByText("Saved")).toBeVisible();
    expect(profiles).toHaveLength(2);
    expect(profiles[1]).toEqual(profiles[0]);
    expect(hz.now.profile_revision).toBe(2);
  });

  it("counts right after a change elsewhere, which stays, and its Undo takes back only its own part", async () => {
    const { hz } = shown();
    const { panel } = await editor();
    hz.elsewhere({ shirt: "rose" }); // the page has not heard of it
    await user.click(panel.getByRole("radio", { name: "Teal" }));
    expect(await screen.findByText("Saved")).toBeVisible();
    expect(hz.now.appearance).toMatchObject({ hat: "teal", shirt: "rose" });
    hz.elsewhere({ beard: "long" });
    await user.click(screen.getByRole("button", { name: "Undo" }));
    expect(await screen.findByText("Back as it was")).toBeVisible();
    expect(hz.now.appearance).toMatchObject({ shirt: "rose", beard: "long" });
    expect(hz.now.appearance?.hat ?? null).toBeNull();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("says nothing more of a press, and offers no Undo, once the same part was changed again", async () => {
    const { hz, client } = shown();
    const { panel } = await editor();
    await user.click(panel.getByRole("radio", { name: "Teal" }));
    expect(await screen.findByText("Saved")).toBeVisible();
    hz.elsewhere({ hat: "green" });
    await act(() => client.invalidateQueries({ queryKey: keys.heinzel.session(sessionId) }));
    await waitFor(() => expect(panel.getByRole("radio", { name: "Green" })).toBeChecked());
    expect(screen.queryByText("Saved")).toBeNull();
    expect(screen.queryByRole("button", { name: "Undo" })).toBeNull();
  });

  it.each([
    [
      "hz's own reason",
      () => ({ status: 400, body: { error: "This Heinzel is busy with an update" } }),
      "Not saved. This Heinzel is busy with an update.",
    ],
    [
      "a look hz can't read",
      () => ({ status: 422, body: { detail: [{ msg: "Extra inputs are not permitted" }] } }),
      "Not saved. hz could not read what this page sent. Reload the page and try again.",
    ],
    [
      "no answer at all",
      () => {
        throw new TypeError("Failed to fetch");
      },
      "Not saved. That did not go through. Try again.",
    ],
  ])("says why it was not saved: %s; the words go with a newer look", async (_, answer, words) => {
    const { hz, client } = shown({ answer });
    const { panel } = await editor();
    await user.click(panel.getByRole("radio", { name: "Teal" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(words);
    expect(panel.getByRole("radio", { name: "Teal" })).not.toBeChecked();
    hz.elsewhere({ hat: "green" });
    await act(() => client.invalidateQueries({ queryKey: keys.heinzel.session(sessionId) }));
    await waitFor(() => expect(panel.getByRole("radio", { name: "Green" })).toBeChecked());
    expect(screen.queryByRole("alert")).toBeNull();
  });
});
