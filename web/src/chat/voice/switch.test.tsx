// The switch "Speak instead of typing" while a chat is open, with the page's real way of asking hz (ADR 0230).
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useRef, useState } from "react";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { useSetSetting } from "@/api/queries";
import { Providers, queryClient } from "@/app/providers";
import { mockApi } from "@/test/render";
import { ChatField } from "../add/ChatField";
import { useThings } from "../add/things";
import * as recorder from "./record";
import { forgetHearing } from "./server";

const discard = vi.fn();
const record = vi.spyOn(recorder, "record");
let on = true;

beforeEach(() => {
  vi.clearAllMocks();
  forgetHearing();
  vi.spyOn(recorder, "canRecord").mockReturnValue(true);
  record.mockResolvedValue({ level: () => 0.5, finish: () => Promise.resolve(new Blob()), discard });
  window.matchMedia ??= vi.fn().mockReturnValue({ matches: false }) as never;
});
afterEach(() => vi.unstubAllGlobals());

const hz = () =>
  mockApi({
    "/api/heinzel/hearing": () => ({ ready: on, most_seconds: 120, languages: on ? ["de", "en"] : [], missing: [] }),
    "/api/system/config/set": (request: Request) => {
      on = new URL(request.url).searchParams.get("value") === "true";
      return {};
    },
  }).calls;

function Field({ chat }: { chat: string }) {
  const things = useThings(chat);
  const input = useRef<HTMLTextAreaElement>(null);
  const [text, setText] = useState("");
  return (
    <ChatField
      sessionId={chat}
      name="Helmi"
      things={things}
      signs={[]}
      onSigns={() => {}}
      input={input}
      id={chat}
      label={chat}
      value={text}
      maxLength={1000}
      placeholder="Message Helmi"
      disabled={false}
      onValue={setText}
      onKeyDown={() => {}}
      send={{ label: "Send", disabled: !text }}
    />
  );
}
function Page() {
  const save = useSetSetting();
  const [second, setSecond] = useState(false);
  const set = (value: string) => () => save.mutate({ key: "hz.heinzel_voice", value });
  return (
    <>
      <button type="button" onClick={set("false")}>
        Off
      </button>
      <button type="button" onClick={set("true")}>
        On
      </button>
      <button type="button" onClick={() => setSecond(true)}>
        Another chat
      </button>
      <Field chat="first" />
      {second && <Field chat="second" />}
    </>
  );
}
const show = () =>
  render(
    <Providers client={queryClient()}>
      <MemoryRouter>
        <Page />
      </MemoryRouter>
    </Providers>,
  );
const press = (name: string) => userEvent.click(screen.getByRole("button", { name }));
const microphones = () => screen.queryAllByRole("button", { name: "Speak" });

it("switched off the microphone goes from open chats and new ones, switched on it comes back", async () => {
  on = true;
  hz();
  show();
  await waitFor(() => expect(microphones()).toHaveLength(1));
  await press("Off");
  await waitFor(() => expect(microphones()).toHaveLength(0));
  await press("Another chat");
  await act(() => new Promise((resolve) => setTimeout(resolve, 20)));
  expect(microphones()).toHaveLength(0);
  await press("On");
  await waitFor(() => expect(microphones()).toHaveLength(2));
});

it("switched off while somebody speaks, it lets go of the microphone", async () => {
  on = true;
  hz();
  show();
  await waitFor(() => expect(microphones()).toHaveLength(1));
  await press("Speak");
  await screen.findByRole("button", { name: "Done speaking" });
  await press("Off");
  await waitFor(() => expect(discard).toHaveBeenCalled());
  expect(screen.queryByRole("button", { name: "Done speaking" })).toBeNull();
});

it("switched elsewhere, it is known once the person comes back to this window", async () => {
  on = true;
  hz();
  show();
  await waitFor(() => expect(microphones()).toHaveLength(1));
  on = false;
  fireEvent.focus(window);
  await waitFor(() => expect(microphones()).toHaveLength(0));
});
