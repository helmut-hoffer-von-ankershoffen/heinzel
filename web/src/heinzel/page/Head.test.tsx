// The top of a Heinzel's page: its look and its name are saved at once and can be taken back; what it helps with is a
// sentence one can change.
import { useQuery } from "@tanstack/react-query";
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createRef } from "react";
import { describe, expect, it } from "vitest";
import type { HeinzelJobs } from "@/heinzel/jobs/types";
import { renderPage, sessionId, snapshot } from "@/test/heinzelPage";
import { heinzelJobs, view } from "@/test/jobs";
import { expectAccessible, mockApi } from "@/test/render";
import { Head } from "./Head";

type Sent = { name: string; appearance: { hat?: string | null }; expected_revision: number };

const heading = createRef<HTMLHeadingElement>();

/** As the page does it: what hz answers to a change is what is shown next. */
function Page({ first, jobs }: { first: typeof snapshot; jobs: HeinzelJobs }) {
  const { data } = useQuery({
    queryKey: ["heinzel", "session", sessionId],
    queryFn: () => first,
    initialData: first,
    staleTime: Number.POSITIVE_INFINITY,
  });
  return <Head snapshot={data} jobs={jobs} activity={undefined} mood={null} heading={heading} />;
}

/** `refused`: somebody else changed it meanwhile. */
function shown({ role = "My day.", jobs = [view()], state = "awake", refused = false, tags = [] as string[] } = {}) {
  const profiles: Sent[] = [];
  const roles: { role: string }[] = [];
  let revision = 1;
  const now = heinzelJobs({ session_id: sessionId, role, jobs });
  mockApi({
    "/api/heinzel/session": { ...snapshot, state },
    "/api/heinzel/jobs": now,
    "/api/heinzel/note": { row: { mark: { strangers: false }, tags }, sections: [], links_to: [] },
    "/api/heinzel/latest-profile-proposal": null,
    "/api/heinzel/profile": async (request: Request) => {
      const body = (await request.clone().json()) as Sent;
      profiles.push(body);
      if (refused) return { status: 409, body: { error: "stale" } };
      revision += 1;
      return { ...snapshot, name: body.name, appearance: body.appearance, profile_revision: revision };
    },
    "/api/heinzel/set-role": async (request: Request) => {
      roles.push(await request.clone().json());
      return now;
    },
  });
  const first = { ...snapshot, state } as typeof snapshot;
  const page = renderPage(<Page first={first} jobs={now} />);
  return { profiles, roles, ...page };
}

describe("the top of a Heinzel's page", () => {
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
    shown();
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
    expect(profiles[0]).toMatchObject({ name: "Helmi", appearance: { hat: "teal" }, expected_revision: 1 });
    await user.click(await screen.findByRole("button", { name: "Undo" }));
    await waitFor(() => expect(profiles).toHaveLength(2));
    expect(profiles[1]?.appearance.hat ?? null).toBeNull();
    expect(profiles[1]?.expected_revision).toBe(2);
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
    shown({ refused: true });
    await user.click(screen.getByRole("button", { name: "Change the name" }));
    await user.type(screen.getByRole("textbox", { name: "Name" }), "Otto{Enter}");
    expect(await screen.findByRole("alert")).toHaveTextContent("Not saved.");
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Helmi");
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
    expect(screen.getByText("Your Heinzel: a little helper that works for you.")).toBeVisible();
  });

  it("changes nothing of a retired one", () => {
    shown({ state: "retired" });
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
    expect(screen.getByText("Your Heinzel, retired: Helmi does nothing any more.")).toBeVisible();
  });
});
