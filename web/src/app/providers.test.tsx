// The native app keeps the page while its workspace is out of reach and reports when it is back.
import { useQuery } from "@tanstack/react-query";
import { act, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { api, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import { Loaded } from "@/components/common";
import { Providers, queryClient } from "./providers";

const ready = () => Response.json({ handle: "studio" });
let answer: () => Response = ready;

function Profile() {
  const query = useQuery({ queryKey: ["profile"], queryFn: () => unwrap(api.GET("/org/show")), retry: false });
  return (
    <>
      <p>read: {query.status}</p>
      <Loaded query={query}>{() => <input aria-label="Note" />}</Loaded>
    </>
  );
}

/** The calendar asks with a plain request of its own. */
function Agenda() {
  const query = useQuery({
    queryKey: keys.org.agenda,
    queryFn: async () => (await fetch("/api/org/agenda")).json(),
    retry: false,
  });
  return <p>{query.isError ? "agenda: ?" : "agenda: read"}</p>;
}

beforeEach(() => {
  answer = ready;
  vi.stubGlobal("heinzelDesktop", { workspaces: { open: vi.fn(), currentName: async () => "Studio" } });
  vi.stubGlobal("fetch", async () => answer());
});
afterEach(() => vi.unstubAllGlobals());

const open = async (screenful: React.ReactNode) => {
  const client = queryClient();
  render(<Providers client={client}>{screenful}</Providers>);
  const refresh = () => act(async () => client.refetchQueries());
  return { refresh };
};

it("keeps a page and what is written in it while the workspace is out of reach, and only a refusal hides it", async () => {
  const { refresh } = await open(<Profile />);
  const note = (await screen.findByLabelText("Note")) as HTMLInputElement;
  note.value = "half a sentence";
  answer = () => {
    throw new TypeError("Load failed");
  };
  await refresh();
  await screen.findByText("read: error");
  expect(note).toBeVisible();
  expect(note).toHaveValue("half a sentence");
  expect(screen.queryByRole("alert"), "the app says it, not every panel").toBeNull();
  answer = () => Response.json({ error: "refused" }, { status: 403 });
  await refresh();
  await waitFor(() => expect(note).not.toBeVisible());
  answer = ready;
  await refresh();
  await waitFor(() => expect(note).toBeVisible());
  expect(note).toHaveValue("half a sentence");
});

it("reads the calendar again as soon as the workspace is back", async () => {
  answer = () => {
    throw new TypeError("Load failed");
  };
  await open(<Agenda />);
  await screen.findByText("agenda: ?");
  answer = ready;
  act(() => void window.dispatchEvent(new Event("hz:workspace-restored")));
  await screen.findByText("agenda: read");
});
