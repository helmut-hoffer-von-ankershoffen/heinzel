import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { useState } from "react";
import { describe, expect, it } from "vitest";
import { Swatches } from "@/heinzel/PersonalHeinzels";
import { shell } from "@/test/fixtures";
import { expectAccessible, mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";

type Section = ReturnType<typeof within>;
/** The Personal Heinzels section, with the card of the first Heinzel chosen. */
async function openAlpha(): Promise<Section> {
  const section = within(await screen.findByRole("region", { name: "Personal Heinzels" }));
  fireEvent.click(await section.findByRole("radio", { name: /^Alpha/ }));
  return section;
}
const swatch = (section: Section, group: string, colour: string) =>
  within(section.getByRole("radiogroup", { name: group })).getByRole("radio", { name: colour });

const first = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";
const second = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAW";
const look = { age: "grown", build: "regular", beard: null, hat: null, shirt: null, accessories: ["scarf"] };
const snapshot = (id: string, name: string) => ({
  session_id: id,
  heinzel_id: id,
  name,
  appearance: look,
  profile_revision: 1,
});
const sessions = [
  { session_id: first, name: "Alpha", state: "proposed" },
  { session_id: second, name: "Beta", state: "proposed" },
];
const checkInSchedule = {
  summary: "Five-minute check-in",
  cron: "*/5 * * * *",
  timezone: "UTC",
  status: "proposed",
  contract_version: 1,
  revision: 1,
  preview_hash: "a".repeat(64),
};

describe("personal identities", () => {
  it("previews and saves one session without replacing another's look", async () => {
    const saved: unknown[] = [];
    let stored = snapshot(first, "Alpha");
    mockApi({
      ...shell,
      "/api/heinzel/sessions": { sessions },
      "/api/heinzel/session": (request: Request) =>
        new URL(request.url).searchParams.get("session_id") === first ? stored : snapshot(second, "Beta"),
      "/api/heinzel/profile": async (request: Request) => {
        const body = await request.json();
        saved.push(body);
        stored = { ...snapshot(body.session_id, body.name), appearance: body.appearance, profile_revision: 2 };
        return stored;
      },
    });
    renderAt("/heinzel");
    const section = await openAlpha();
    const name = await section.findByLabelText("Name");
    fireEvent.change(name, { target: { value: "Named helper" } });
    fireEvent.click(swatch(section, "Hat colour", "Blue"));
    expect(section.getByRole("img", { name: /Appearance preview/ })).toBeInTheDocument();
    fireEvent.click(section.getByRole("button", { name: "Save name and look" }));
    await waitFor(() => expect(saved).toHaveLength(1));
    expect(saved[0]).toMatchObject({
      session_id: first,
      name: "Named helper",
      expected_revision: 1,
      appearance: { hat: "blue", accessories: ["scarf"] },
    });
    await waitFor(() => expect(section.getByRole("radio", { name: /^Alpha/ })).not.toBeDisabled());
    fireEvent.click(section.getByRole("radio", { name: /^Beta/ }));
    await waitFor(() => expect(section.getByLabelText("Name")).toHaveValue("Beta"));
    expect(swatch(section, "Hat colour", "Follow theme")).toBeChecked();
    fireEvent.click(section.getByRole("radio", { name: /^Alpha/ }));
    await waitFor(() => expect(section.getByLabelText("Name")).toHaveValue("Named helper"));
    expect(swatch(section, "Hat colour", "Blue")).toBeChecked();
  });

  it("lets a person choose and save the closed-set accessories shown in the preview", async () => {
    const saved: Record<string, unknown>[] = [];
    mockApi({
      ...shell,
      "/api/heinzel/sessions": { sessions },
      "/api/heinzel/session": snapshot(first, "Alpha"),
      "/api/heinzel/profile": async (request: Request) => {
        const profile = (await request.json()) as Record<string, unknown>;
        saved.push(profile);
        return {
          ...snapshot(first, "Alpha"),
          appearance: profile.appearance,
          profile_revision: 2,
        };
      },
    });
    renderAt("/heinzel");
    const section = await openAlpha();
    const scarf = await section.findByLabelText("Scarf");
    expect(scarf).toBeChecked();
    fireEvent.click(scarf);
    fireEvent.click(section.getByLabelText("Umbrella"));
    fireEvent.click(section.getByLabelText("Sunglasses"));
    expect(section.getByRole("img", { name: /with an umbrella, wearing sunglasses/ })).toBeInTheDocument();
    fireEvent.click(section.getByRole("button", { name: "Save name and look" }));
    await waitFor(() => expect(saved).toHaveLength(1));
    expect(saved[0]?.appearance).toMatchObject({ accessories: ["umbrella", "sunglasses"] });
  });

  it("restores an unsaved name and look after reload without leaking them to another Heinzel", async () => {
    const firstDraft = `hz.personal-heinzel.profile-draft.${first}`;
    const secondDraft = `hz.personal-heinzel.profile-draft.${second}`;
    sessionStorage.removeItem(firstDraft);
    sessionStorage.removeItem(secondDraft);
    mockApi({
      ...shell,
      "/api/heinzel/sessions": { sessions },
      "/api/heinzel/session": (request: Request) => {
        const id = new URL(request.url).searchParams.get("session_id");
        return snapshot(id === second ? second : first, id === second ? "Beta" : "Alpha");
      },
    });
    const firstView = renderAt("/heinzel");
    let section = await openAlpha();
    const name = await section.findByLabelText("Name");
    fireEvent.change(name, { target: { value: "Styled Alpha" } });
    fireEvent.click(section.getByLabelText("Umbrella"));
    await waitFor(() => expect(sessionStorage.getItem(firstDraft)).not.toBeNull());
    firstView.unmount();

    // Whether the picker was already held when the restored draft first appeared, before anything else could run.
    const heldAtFirstSight: boolean[] = [];
    const observer = new MutationObserver(() => {
      if (heldAtFirstSight.length || !screen.queryByDisplayValue("Styled Alpha")) return;
      heldAtFirstSight.push((screen.getByRole("radio", { name: /^Beta/ }) as HTMLButtonElement).disabled);
    });
    observer.observe(document.body, { childList: true, subtree: true });
    const secondView = renderAt("/heinzel");
    section = await openAlpha();
    await waitFor(() => expect(section.getByLabelText("Name")).toHaveValue("Styled Alpha"));
    expect(section.getByLabelText("Umbrella")).toBeChecked();
    // Unsaved edits hold the picker, so the other Heinzel is opened in a fresh view.
    expect(section.getByRole("radio", { name: /^Beta/ })).toBeDisabled();
    observer.disconnect();
    expect(heldAtFirstSight).toEqual([true]);
    secondView.unmount();
    renderAt("/heinzel");
    section = within(await screen.findByRole("region", { name: "Personal Heinzels" }));
    fireEvent.click(await section.findByRole("radio", { name: /^Beta/ }));
    await waitFor(() => expect(section.getByLabelText("Name")).toHaveValue("Beta"));
    expect(section.getByLabelText("Umbrella")).not.toBeChecked();
    sessionStorage.removeItem(firstDraft);
    sessionStorage.removeItem(secondDraft);
  });

  it("opens the chat only after the selected profile is saved, and confirms the save", async () => {
    let stored = { ...snapshot(first, "Alpha"), messages: [], schedule: null };
    mockApi({
      ...shell,
      "/api/heinzel/sessions": { sessions },
      "/api/heinzel/session": () => stored,
      "/api/heinzel/profile": async (request: Request) => {
        const body = await request.json();
        stored = {
          ...stored,
          name: body.name,
          appearance: body.appearance,
          profile_revision: 2,
        };
        return stored;
      },
    });
    renderAt("/heinzel");
    const section = await openAlpha();
    fireEvent.change(await section.findByLabelText("Name"), { target: { value: "Moss" } });
    expect(section.getByRole("button", { name: "Chat with Alpha" })).toBeDisabled();
    expect(section.getByText(/Save or discard your changes before you chat/)).toBeInTheDocument();
    // Choices read as words, never as the stored values.
    expect(within(section.getByLabelText("Age")).getByRole("option", { name: "Grown" })).toHaveValue("grown");
    fireEvent.click(section.getByRole("button", { name: "Save name and look" }));
    const chatButton = await section.findByRole("button", { name: "Chat with Moss" });
    expect(chatButton).toBeEnabled();
    expect(section.getByText("Saved.")).toBeInTheDocument();
    fireEvent.click(chatButton);
    const chat = within(await screen.findByRole("complementary", { name: "Chat" }));
    expect(await chat.findByRole("heading", { name: "Moss" })).toBeInTheDocument();
    fireEvent.click(chat.getByRole("button", { name: /^More: / }));
    expect(await chat.findByRole("button", { name: "Five-minute check-in" })).toBeEnabled();
  });

  it("creates nothing until the styled draft is saved, then lands in its chat for the schedule", async () => {
    let stored = {
      ...snapshot(first, "New Heinzel"),
      messages: [],
      schedule: null as null | typeof checkInSchedule | (typeof checkInSchedule & { status: "active"; revision: 2 }),
    };
    const review = {
      id: "0123456789abcdef",
      personal_session_id: first,
      title: "Check-in approval",
      messages: [],
      actions: [
        {
          id: "schedule-action",
          tool: "heinzel_schedule_control",
          module: "heinzel",
          operation: "schedule-control",
          command: "hz heinzel schedule-control",
          arguments: {
            session_id: first,
            request_id: "approval-request",
            expected_revision: 1,
            action: "activate",
            expected_contract_version: 1,
            expected_preview_hash: checkInSchedule.preview_hash,
          },
          status: "pending",
        },
      ],
      costs: { spent_usd: 0, session_max_usd: 2, message_max_usd: 0.2 },
    };
    const created: Record<string, unknown>[] = [];
    mockApi({
      ...shell,
      "/api/heinzel/sessions": { sessions: [] },
      "/api/heinzel/new-chat": async (request: Request) => {
        const body = await request.json();
        created.push(body);
        stored = { ...stored, name: body.name, appearance: body.appearance };
        return stored;
      },
      "/api/heinzel/session": () => stored,
      "/api/heinzel/profile": async (request: Request) => {
        const body = await request.json();
        stored = { ...stored, name: body.name, appearance: body.appearance, profile_revision: 2 };
        return stored;
      },
      "/api/heinzel/propose-check-in": () => {
        stored = { ...stored, schedule: checkInSchedule };
        return stored;
      },
      "/api/system/runner/chat/propose-schedule-control": review,
      "/api/system/runner/chat/confirm": () => {
        stored = { ...stored, schedule: { ...checkInSchedule, status: "active", revision: 2 } };
        return {
          ...review,
          actions: [{ ...review.actions[0], status: "done", result: "schedule active" }],
        };
      },
    });
    renderAt("/heinzel");
    const section = within(await screen.findByRole("region", { name: "Personal Heinzels" }));
    fireEvent.click(await section.findByRole("button", { name: "Create a personal Heinzel" }));
    // The draft is local: it has a preview and no name yet, and nothing was sent.
    const save = await section.findByRole("button", { name: "Save and chat" });
    expect(save).toBeDisabled();
    fireEvent.change(section.getByLabelText("Name"), { target: { value: "Moss" } });
    fireEvent.click(swatch(section, "Hat colour", "Teal"));
    expect(section.getByRole("img", { name: /Appearance preview/ }).querySelector('[fill="#1F9488"]')).not.toBeNull();
    expect(created).toHaveLength(0);
    fireEvent.click(save);
    await waitFor(() => expect(created).toHaveLength(1));
    expect(created[0]).toMatchObject({
      request_id: expect.any(String),
      name: "Moss",
      appearance: { age: "grown", build: "regular", hat: "teal" },
    });
    expect(sessionStorage.getItem("hz.personal-heinzel.new-draft")).toBeNull();
    const chat = within(await screen.findByRole("complementary", { name: "Chat" }));
    expect(await chat.findByRole("heading", { name: "Moss" })).toBeInTheDocument();
    fireEvent.click(chat.getByRole("button", { name: /^More: / }));
    fireEvent.click(await chat.findByRole("button", { name: "Five-minute check-in" }));
    fireEvent.click(await chat.findByRole("button", { name: "Propose check-in schedule" }));
    fireEvent.click(await chat.findByRole("button", { name: "Review activation in chat" }));
    fireEvent.click(await chat.findByRole("button", { name: "Confirm" }));
    expect(await chat.findByText("active")).toBeInTheDocument();
  });

  it("retries an uncertain save using exactly the same id and payload", async () => {
    const attempts: unknown[] = [];
    mockApi({
      ...shell,
      "/api/heinzel/sessions": { sessions },
      "/api/heinzel/session": snapshot(first, "Alpha"),
      "/api/heinzel/profile": async (request: Request) => {
        const body = await request.json();
        attempts.push(body);
        return attempts.length === 1
          ? { status: 503, body: { error: "unknown" } }
          : { ...snapshot(first, body.name), appearance: body.appearance, profile_revision: 2 };
      },
    });
    renderAt("/heinzel");
    const section = await openAlpha();
    fireEvent.change(await section.findByLabelText("Name"), { target: { value: "New name" } });
    fireEvent.click(section.getByRole("button", { name: "Save name and look" }));
    const retry = await section.findByRole("button", { name: "Retry save" });
    expect(section.getByRole("radio", { name: /^Alpha/ })).toBeDisabled();
    fireEvent.click(retry);
    await waitFor(() => expect(attempts).toHaveLength(2));
    expect(attempts[1]).toEqual(attempts[0]);
    await waitFor(() => expect(section.getByRole("radio", { name: /^Alpha/ })).not.toBeDisabled());
  });

  it("restores an uncertain profile save after reload and retries the exact request", async () => {
    const attempts: unknown[] = [];
    const key = `hz.personal-heinzel.profile-save.${first}`;
    sessionStorage.removeItem(key);
    mockApi({
      ...shell,
      "/api/heinzel/sessions": { sessions },
      "/api/heinzel/session": snapshot(first, "Alpha"),
      "/api/heinzel/profile": async (request: Request) => {
        const body = await request.json();
        attempts.push(body);
        return attempts.length === 1
          ? { status: 503, body: { detail: "acknowledgement lost" } }
          : { ...snapshot(first, "Reloaded Alpha"), appearance: look, profile_revision: 2 };
      },
    });
    const firstView = renderAt("/heinzel");
    let section = await openAlpha();
    fireEvent.change(await section.findByLabelText("Name"), { target: { value: "Reloaded Alpha" } });
    fireEvent.click(section.getByRole("button", { name: "Save name and look" }));
    await section.findByRole("button", { name: "Retry save" });
    expect(sessionStorage.getItem(key)).not.toBeNull();
    firstView.unmount();

    renderAt("/heinzel");
    section = await openAlpha();
    fireEvent.click(await section.findByRole("button", { name: "Retry save" }));
    await waitFor(() => expect(attempts).toHaveLength(2));
    expect(attempts[1]).toEqual(attempts[0]);
    await waitFor(() => expect(sessionStorage.getItem(key)).toBeNull());
  });

  it("settles a committed but unacknowledged save after reload without sending it again", async () => {
    let attempts = 0;
    const key = `hz.personal-heinzel.profile-save.${first}`;
    sessionStorage.removeItem(key);
    let stored = snapshot(first, "Alpha");
    mockApi({
      ...shell,
      "/api/heinzel/sessions": { sessions },
      "/api/heinzel/session": () => stored,
      "/api/heinzel/profile": async (request: Request) => {
        attempts += 1;
        const body = await request.json();
        stored = { ...snapshot(first, body.name), appearance: body.appearance, profile_revision: 2 };
        return { status: 503, body: { detail: "acknowledgement lost after commit" } };
      },
    });
    const firstView = renderAt("/heinzel");
    let section = await openAlpha();
    fireEvent.change(await section.findByLabelText("Name"), { target: { value: "Committed Alpha" } });
    fireEvent.click(section.getByRole("button", { name: "Save name and look" }));
    await section.findByRole("button", { name: "Retry save" });
    firstView.unmount();

    renderAt("/heinzel");
    section = await openAlpha();
    await waitFor(() => expect(section.getByLabelText("Name")).toHaveValue("Committed Alpha"));
    // The reloaded profile holds exactly this save at a newer revision: settled, not an unresolved save.
    expect(await section.findByRole("button", { name: "Save name and look" })).toBeInTheDocument();
    expect(section.queryByRole("button", { name: "Retry save" })).toBeNull();
    expect(section.queryByText(/unresolved/i)).toBeNull();
    expect(attempts).toBe(1);
    await waitFor(() => expect(sessionStorage.getItem(key)).toBeNull());
  });

  it("shows the saved profile after a reload that came between a save's commit and its handling", async () => {
    // A phone reloaded as the 200 arrived: the request is still stored, and the profile already holds it.
    const key = `hz.personal-heinzel.profile-save.${first}`;
    const blue = { ...look, hat: "blue" };
    sessionStorage.setItem(
      key,
      JSON.stringify({ request_id: "answered-save", name: "Alpha", appearance: blue, expected_revision: 1 }),
    );
    let attempts = 0;
    mockApi({
      ...shell,
      "/api/heinzel/sessions": { sessions },
      "/api/heinzel/session": { ...snapshot(first, "Alpha"), appearance: blue, profile_revision: 2 },
      "/api/heinzel/profile": () => {
        attempts += 1;
        return { status: 503, body: {} };
      },
    });
    renderAt("/heinzel");
    const section = await openAlpha();
    expect(await section.findByRole("button", { name: "Save name and look" })).toBeInTheDocument();
    expect(section.queryByRole("button", { name: "Retry save" })).toBeNull();
    expect(section.queryByRole("button", { name: "Check saved profile" })).toBeNull();
    expect(section.queryByText(/unresolved/i)).toBeNull();
    await waitFor(() => expect(sessionStorage.getItem(key)).toBeNull());
    expect(attempts).toBe(0);
  });

  it("reads a settled save as saved when the server spells the same look in its own key order", async () => {
    // The server answers with every field, nulls included, in its own order; the stored request has only some.
    const key = `hz.personal-heinzel.profile-save.${first}`;
    const requested = { hat: "teal", build: "regular", age: "grown" };
    sessionStorage.setItem(
      key,
      JSON.stringify({ request_id: "answered-save", name: "Alpha", appearance: requested, expected_revision: 1 }),
    );
    // The edit that save sent is still kept as the unsaved draft from before it.
    sessionStorage.setItem(
      `hz.personal-heinzel.profile-draft.${first}`,
      JSON.stringify({ name: "Alpha", appearance: requested }),
    );
    const served = { age: "grown", beard: null, build: "regular", hat: "teal", shirt: null, accessories: [] };
    mockApi({
      ...shell,
      "/api/heinzel/sessions": { sessions },
      "/api/heinzel/session": { ...snapshot(first, "Alpha"), appearance: served, profile_revision: 2 },
    });
    renderAt("/heinzel");
    const section = await openAlpha();
    expect(await section.findByRole("button", { name: "Chat with Alpha" })).toBeEnabled();
    expect(section.queryByRole("button", { name: "Discard unsaved name and look" })).toBeNull();
  });

  it("allows an explicit retry when a profile changed while an old save was unresolved", async () => {
    const attempts: unknown[] = [];
    const key = `hz.personal-heinzel.profile-save.${first}`;
    sessionStorage.setItem(
      key,
      JSON.stringify({ request_id: "uncertain-save", name: "Old draft", appearance: look, expected_revision: 1 }),
    );
    mockApi({
      ...shell,
      "/api/heinzel/sessions": { sessions },
      "/api/heinzel/session": { ...snapshot(first, "Updated elsewhere"), profile_revision: 2 },
      "/api/heinzel/profile": async (request: Request) => {
        attempts.push(await request.json());
        return { ...snapshot(first, "Updated elsewhere"), profile_revision: 3 };
      },
    });
    renderAt("/heinzel");
    const section = await openAlpha();
    expect(await section.findByRole("alert")).toHaveTextContent(/profile changed while this save was unresolved/i);
    expect(section.getByRole("button", { name: "Retry save" })).toBeEnabled();
    expect(attempts).toHaveLength(0);
    fireEvent.click(section.getByRole("button", { name: "Check saved profile" }));
    await waitFor(() => expect(section.getByLabelText("Name")).toHaveValue("Updated elsewhere"));
    expect(sessionStorage.getItem(key)).toBeNull();
  });

  it("keeps a pending save when a reload sees the original revision", async () => {
    const key = `hz.personal-heinzel.profile-save.${first}`;
    const request = { request_id: "delayed-save", name: "Delayed", appearance: look, expected_revision: 1 };
    sessionStorage.setItem(key, JSON.stringify(request));
    let attempts = 0;
    mockApi({
      ...shell,
      "/api/heinzel/sessions": { sessions },
      "/api/heinzel/session": snapshot(first, "Alpha"),
      "/api/heinzel/profile": () => {
        attempts += 1;
        return { status: 503, body: {} };
      },
    });
    renderAt("/heinzel");
    const section = await openAlpha();
    fireEvent.click(await section.findByRole("button", { name: "Check saved profile" }));
    await section.findByText(/could not confirm the save/i);
    expect(JSON.parse(sessionStorage.getItem(key) ?? "null")).toEqual(request);
    expect(section.getByLabelText("Name")).toHaveValue("Delayed");
    expect(section.getByRole("radio", { name: /^Alpha/ })).toBeDisabled();
    expect(attempts).toBe(0);
  });

  it("keeps the creation request and its exact name and look when a response is lost", async () => {
    const attempts: unknown[] = [];
    mockApi({
      ...shell,
      "/api/heinzel/sessions": { sessions },
      "/api/heinzel/new-chat": async (request: Request) => {
        const body = await request.json();
        attempts.push(body);
        return attempts.length === 1 ? { status: 503, body: { detail: "unknown" } } : snapshot(first, body.name);
      },
      "/api/heinzel/session": snapshot(first, "Fern"),
    });
    const mounted = renderAt("/heinzel?create=1");
    let section = within(await screen.findByRole("region", { name: "Personal Heinzels" }));
    fireEvent.change(await section.findByLabelText("Name"), { target: { value: "Fern" } });
    fireEvent.click(section.getByLabelText("Umbrella"));
    fireEvent.click(section.getByRole("button", { name: "Save and chat" }));
    await section.findByRole("button", { name: "Retry creation" });
    expect(section.getByRole("alert")).toHaveTextContent(/Could not confirm creation/);
    expect(section.getByLabelText("Name")).toBeDisabled();
    mounted.unmount();
    // A reload brings the unconfirmed draft back by itself, so the retry is the same request.
    renderAt("/heinzel");
    section = within(await screen.findByRole("region", { name: "Personal Heinzels" }));
    fireEvent.click(await section.findByRole("button", { name: "Retry creation" }));
    await waitFor(() => expect(attempts).toHaveLength(2));
    expect(attempts[1]).toEqual(attempts[0]);
    expect(attempts[0]).toMatchObject({ name: "Fern", appearance: { accessories: ["umbrella"] } });
    await waitFor(() => expect(sessionStorage.getItem("hz.personal-heinzel.new-draft")).toBeNull());
  });

  it("discards a draft without creating anything", async () => {
    const { calls } = mockApi({ ...shell, "/api/heinzel/sessions": { sessions } });
    const { container } = renderAt("/heinzel?create=1");
    const section = within(await screen.findByRole("region", { name: "Personal Heinzels" }));
    fireEvent.change(await section.findByLabelText("Name"), { target: { value: "Passing thought" } });
    await waitFor(() => expect(sessionStorage.getItem("hz.personal-heinzel.new-draft")).not.toBeNull());
    await expectAccessible(container);
    fireEvent.click(section.getByRole("button", { name: "Discard draft" }));
    expect(await section.findByRole("button", { name: "Create a personal Heinzel" })).toBeEnabled();
    expect(section.queryByLabelText("Name")).not.toBeInTheDocument();
    expect(sessionStorage.getItem("hz.personal-heinzel.new-draft")).toBeNull();
    expect(calls.some((call) => new URL(call.url).pathname.endsWith("/heinzel/new-chat"))).toBe(false);
  });

  it("reloads the server profile after a stale revision without overwriting it", async () => {
    // The server's profile changes when the save is refused; the chat beside the page reads the same Heinzel too.
    let changed = false;
    let refuseSave!: () => void;
    const saveResponse = new Promise<void>((resolve) => {
      refuseSave = resolve;
    });
    mockApi({
      ...shell,
      "/api/heinzel/sessions": { sessions },
      "/api/heinzel/session": () =>
        changed ? { ...snapshot(first, "Updated elsewhere"), profile_revision: 2 } : snapshot(first, "Alpha"),
      "/api/heinzel/profile": async () => {
        await saveResponse;
        changed = true;
        return { status: 400, body: { error: "This Heinzel's profile changed" } };
      },
    });
    const { container } = renderAt("/heinzel");
    const section = await openAlpha();
    fireEvent.change(await section.findByLabelText("Name"), { target: { value: "My draft" } });
    fireEvent.click(section.getByRole("button", { name: "Save name and look" }));
    const check = await section.findByRole("button", { name: "Check saved profile" });
    expect(check).toBeDisabled();
    refuseSave();
    await waitFor(() => expect(check).toBeEnabled());
    fireEvent.click(check);
    await waitFor(() => expect(section.getByLabelText("Name")).toHaveValue("Updated elsewhere"));
    await expectAccessible(container);
  });
  it("keeps an uncertain save when an acknowledgement has the wrong identity", async () => {
    mockApi({
      ...shell,
      "/api/heinzel/sessions": { sessions },
      "/api/heinzel/session": snapshot(first, "Alpha"),
      "/api/heinzel/profile": { ...snapshot(second, "Wrong"), profile_revision: 2 },
    });
    renderAt("/heinzel");
    const section = await openAlpha();
    await section.findByLabelText("Name");
    fireEvent.click(section.getByRole("button", { name: "Save name and look" }));
    expect(await section.findByRole("button", { name: "Retry save" })).toBeInTheDocument();
    expect(section.getByRole("radio", { name: /^Alpha/ })).toBeDisabled();
  });
  it("keeps the pending save when the acknowledgement contains different profile values", async () => {
    mockApi({
      ...shell,
      "/api/heinzel/sessions": { sessions },
      "/api/heinzel/session": snapshot(first, "Alpha"),
      "/api/heinzel/profile": { ...snapshot(first, "Other profile"), profile_revision: 2 },
    });
    renderAt("/heinzel");
    const section = await openAlpha();
    fireEvent.change(await section.findByLabelText("Name"), { target: { value: "My draft" } });
    fireEvent.click(section.getByRole("button", { name: "Save name and look" }));
    expect(await section.findByRole("button", { name: "Retry save" })).toBeInTheDocument();
    expect(section.getByLabelText("Name")).toHaveValue("My draft");
    expect(section.getByRole("radio", { name: /^Alpha/ })).toBeDisabled();
  });
});

/** A colour choice the test owns, as the profile editor holds one. */
function Picker() {
  const [value, setValue] = useState<"teal" | "blue" | null>("teal");
  return (
    <Swatches label="Hat colour" palette={{ teal: "#0f766e", blue: "#1d4ed8" }} value={value} onChange={setValue} />
  );
}

describe("colour swatches", () => {
  it("are one radio group: one tab stop, arrow keys, Home and End choose and move the focus", () => {
    render(<Picker />);
    const group = screen.getByRole("radiogroup", { name: "Hat colour" });
    const [theme, teal, blue] = within(group).getAllByRole("radio");
    expect([theme, teal, blue].map((radio) => radio?.getAttribute("tabindex"))).toEqual(["-1", "0", "-1"]);
    teal?.focus();
    fireEvent.keyDown(teal as HTMLElement, { key: "ArrowRight" });
    expect(blue).toHaveAttribute("aria-checked", "true");
    expect(blue).toHaveFocus();
    expect(blue).toHaveAttribute("tabindex", "0");
    fireEvent.keyDown(blue as HTMLElement, { key: "ArrowDown" });
    expect(theme).toHaveAttribute("aria-checked", "true");
    expect(theme).toHaveFocus();
    fireEvent.keyDown(theme as HTMLElement, { key: "End" });
    expect(blue).toHaveFocus();
    fireEvent.keyDown(blue as HTMLElement, { key: "Home" });
    expect(theme).toHaveAttribute("aria-checked", "true");
    fireEvent.keyDown(theme as HTMLElement, { key: "ArrowLeft" });
    expect(blue).toHaveAttribute("aria-checked", "true");
  });
});
