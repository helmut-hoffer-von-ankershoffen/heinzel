import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";
import { MENU_EVENT } from "@/about/menu";
import { api, type SchemaBookmarkList } from "@/api/client";
import { Providers, queryClient } from "@/app/providers";
import { shell } from "@/test/fixtures";
import { expectAccessible, mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";
import { BookmarkNavigation } from "./BookmarkNavigation";
import { BookmarkBar } from "./BookmarkStar";
import { Favicon } from "./Favicon";
import { forgetAskedFavicons } from "./queries";
import { movedList } from "./tree";

const ICON = "data:image/png;base64,iVBORw0KGgo=";
const tree = (): SchemaBookmarkList => ({
  bookmarks: [
    {
      id: "b-1",
      kind: "bookmark",
      title: "Docs",
      url: "https://docs.example/",
      origin: "https://docs.example",
      parent: null,
      depth: 0,
    },
    { id: "b-2", kind: "folder", title: "Work", url: null, origin: null, parent: null, depth: 0 },
    {
      id: "b-3",
      kind: "bookmark",
      title: "Tracker",
      url: "https://tracker.example/",
      origin: "https://tracker.example",
      parent: "b-2",
      depth: 1,
    },
    {
      id: "b-4",
      kind: "bookmark",
      title: "News",
      url: "https://news.example/",
      origin: "https://news.example",
      parent: null,
      depth: 0,
    },
  ],
  favicons: { "https://docs.example": ICON },
  restorable: [],
});

/** The bookmark API over one tree; every write answers the tree, as hz does, and is recorded with its query. */
function bookmarkApi(start: SchemaBookmarkList = tree(), extra: Record<string, unknown> = {}) {
  let current = start;
  const writes: [string, Record<string, string>][] = [];
  const write = (
    name: string,
    change: (list: SchemaBookmarkList, query: Record<string, string>) => SchemaBookmarkList,
  ) =>
    [
      `/api/system/bookmark/${name}`,
      (request: Request) => {
        const query = Object.fromEntries(new URL(request.url).searchParams);
        writes.push([name, query]);
        current = change(current, query);
        return current;
      },
    ] as const;
  const api = mockApi({
    ...shell,
    "/api/system/bookmark/list": () => current,
    // hz asks the sites; here none has an icon unless a test says otherwise. A cache fill, not a change of the tree.
    "/api/system/bookmark/fetch-favicons": () => current,
    ...Object.fromEntries([
      write("add", (list, { url = "", title }) => ({
        ...list,
        bookmarks: [
          ...(list.bookmarks ?? []),
          {
            id: "b-9",
            kind: "bookmark",
            title: title ?? "new.example",
            url,
            origin: new URL(url).origin,
            parent: null,
            depth: 0,
          },
        ],
      })),
      write("folder", (list, { title = "" }) => ({
        ...list,
        bookmarks: [
          ...(list.bookmarks ?? []),
          { id: "b-8", kind: "folder", title, url: null, origin: null, parent: null, depth: 0 },
        ],
      })),
      write("edit", (list, { entry, title = "" }) => ({
        ...list,
        bookmarks: (list.bookmarks ?? []).map((item) => (item.id === entry ? { ...item, title } : item)),
      })),
      write("move", (list) => list),
      write("remove", (list, { entry = "" }) => ({
        ...list,
        bookmarks: (list.bookmarks ?? []).filter((item) => item.id !== entry),
        restorable: [entry],
      })),
      write("restore", () => tree()),
      write("favicon", (list, { origin = "", image = "" }) => ({
        ...list,
        favicons: { ...list.favicons, [origin]: image },
      })),
    ]),
    ...extra,
  });
  return { ...api, writes };
}

afterEach(() => {
  Reflect.deleteProperty(window, "heinzelDesktop");
  forgetAskedFavicons();
});

describe("the navigation's bookmarks", () => {
  const openTree = async () => {
    const view = renderAt("/");
    const tree = await screen.findByRole("tree", { name: "Bookmarks" });
    const items = () => within(tree).getAllByRole("treeitem");
    return { ...view, tree, items, names: () => items().map((item) => item.textContent) };
  };
  afterEach(() => localStorage.removeItem("hz.bookmarks.open"));

  it("shows the whole tree: folders closed at first, bookmarks with favicon and title at every level", async () => {
    bookmarkApi();
    const { container, items, names } = await openTree();
    expect(names()).toEqual(["Docs", "Work", "News"]);
    expect(items()[0]?.querySelector('img[data-favicon="image"]')).toHaveAttribute("src", ICON);
    expect(items()[2]?.querySelector('[data-favicon="fallback"]')).not.toBeNull();
    const work = screen.getByRole("treeitem", { name: "Work" });
    expect(work).toHaveAttribute("aria-expanded", "false");
    fireEvent.click(work);
    expect(work).toHaveAttribute("aria-expanded", "true");
    expect(names()).toEqual(["Docs", "Work", "Tracker", "News"]);
    const tracker = screen.getByRole("treeitem", { name: "Tracker" });
    expect(tracker).toHaveAttribute("aria-level", "2");
    expect(tracker).toHaveAttribute("title", "https://tracker.example/");
    expect(tracker.querySelector('[data-favicon="fallback"]')).not.toBeNull();
    // Chrome has no text links: every row is a button.
    expect(
      within(screen.getByRole("navigation", { name: "Main" })).queryByRole("link", { name: /Docs|Tracker/ }),
    ).toBeNull();
    await expectAccessible(container);
  });

  it("remembers which folders are open", async () => {
    bookmarkApi();
    const first = await openTree();
    fireEvent.click(screen.getByRole("treeitem", { name: "Work" }));
    expect(JSON.parse(localStorage.getItem("hz.bookmarks.open") ?? "[]")).toEqual(["b-2"]);
    first.unmount();
    const { names } = await openTree();
    expect(names()).toEqual(["Docs", "Work", "Tracker", "News"]);
    fireEvent.click(screen.getByRole("treeitem", { name: "Work" }));
    expect(localStorage.getItem("hz.bookmarks.open")).toBe("[]");
  });

  it("ignores a damaged memory of open folders", async () => {
    localStorage.setItem("hz.bookmarks.open", "{not json");
    bookmarkApi();
    expect((await openTree()).names()).toEqual(["Docs", "Work", "News"]);
  });

  it("moves with the arrow keys, opens and folds with right and left, and keeps one tab stop", async () => {
    bookmarkApi();
    const user = userEvent.setup();
    const { items, names } = await openTree();
    expect(items().map((item) => item.tabIndex)).toEqual([0, -1, -1]);
    const focused = () => waitFor(() => expect(document.activeElement).toHaveAttribute("role", "treeitem"));
    const at = (name: string) => waitFor(() => expect(document.activeElement).toHaveTextContent(name));
    (items()[0] as HTMLElement).focus();
    await focused();
    await user.keyboard("{ArrowDown}");
    await at("Work");
    expect(screen.getByRole("treeitem", { name: "Work" }).tabIndex).toBe(0);
    expect(screen.getByRole("treeitem", { name: "Docs" }).tabIndex).toBe(-1);
    await user.keyboard("{ArrowRight}"); // opens the folder
    await waitFor(() => expect(names()).toEqual(["Docs", "Work", "Tracker", "News"]));
    await at("Work");
    await user.keyboard("{ArrowRight}"); // into it
    await at("Tracker");
    await user.keyboard("{ArrowRight}"); // a bookmark has nothing to open
    await at("Tracker");
    await user.keyboard("{ArrowLeft}"); // back to its folder
    await at("Work");
    await user.keyboard("{ArrowLeft}"); // folds it
    await waitFor(() => expect(names()).toEqual(["Docs", "Work", "News"]));
    await user.keyboard("{End}");
    await at("News");
    await user.keyboard("{ArrowDown}"); // nothing below
    await at("News");
    await user.keyboard("{Home}");
    await at("Docs");
    await user.keyboard("{ArrowUp}");
    await at("Docs");
    await user.keyboard("{ArrowDown}{Enter}"); // Enter on a folder toggles it
    await waitFor(() => expect(names()).toEqual(["Docs", "Work", "Tracker", "News"]));
  });

  /** A move answer that really reorders, as hz does. */
  const reordering = () => {
    let current = tree();
    const writes: [string, Record<string, string>][] = [];
    return {
      writes,
      "/api/system/bookmark/list": () => current,
      "/api/system/bookmark/move": (request: Request) => {
        const query = Object.fromEntries(new URL(request.url).searchParams);
        writes.push(["move", query]);
        current = movedList(current, query.entry ?? "", { parent: query.parent ?? null, before: query.before ?? null });
        return current;
      },
    };
  };

  it("reorders with Alt and the arrows, shows it, says where it went and keeps focus", async () => {
    const { writes, ...answers } = reordering();
    bookmarkApi(tree(), answers);
    const user = userEvent.setup();
    const { items, names } = await openTree();
    (items()[0] as HTMLElement).focus();
    await user.keyboard("{Alt>}{ArrowDown}{/Alt}");
    await waitFor(() => expect(names()).toEqual(["Work", "Docs", "News"]));
    expect(writes.at(-1)).toEqual(["move", { entry: "b-1", before: "b-4" }]);
    expect(document.querySelector("[data-bookmarks-said]")).toHaveTextContent("Moved Docs to position 2 of 3.");
    expect(document.activeElement).toHaveTextContent("Docs");
    await user.keyboard("{Alt>}{ArrowDown}{/Alt}");
    await waitFor(() => expect(names()).toEqual(["Work", "News", "Docs"]));
    await user.keyboard("{Alt>}{ArrowDown}{/Alt}");
    expect(document.querySelector("[data-bookmarks-said]")).toHaveTextContent("Docs is already last.");
    await user.keyboard("{Alt>}{ArrowUp}{/Alt}");
    await waitFor(() => expect(names()).toEqual(["Work", "Docs", "News"]));
  });

  it("puts the earlier order back and says so when hz refuses a move", async () => {
    bookmarkApi(tree(), { "/api/system/bookmark/move": () => Response.json({ detail: "Nope" }, { status: 400 }) });
    const user = userEvent.setup();
    const { items, names } = await openTree();
    (items()[0] as HTMLElement).focus();
    await user.keyboard("{Alt>}{ArrowDown}{/Alt}");
    await waitFor(() =>
      expect(document.querySelector("[data-bookmarks-said]")).toHaveTextContent("Docs could not be moved"),
    );
    expect(names()).toEqual(["Docs", "Work", "News"]);
  });

  it("drags by the grip: shows the drop line, moves on release, and Escape cancels", async () => {
    const { writes, ...answers } = reordering();
    bookmarkApi(tree(), answers);
    const { tree: view, names } = await openTree();
    const rect = (top: number) => ({ top, bottom: top + 40, left: 0, right: 200, width: 200, height: 40 }) as DOMRect;
    const rows: Record<string, number> = { "b-1": 0, "b-2": 40, "b-4": 80 };
    for (const [id, top] of Object.entries(rows))
      (view.querySelector(`[data-bookmark="${id}"]`) as HTMLElement).getBoundingClientRect = () => rect(top);
    view.getBoundingClientRect = () => rect(0);
    const grip = view.querySelector('[data-bookmark-grip="b-1"]') as HTMLElement;
    grip.setPointerCapture = vi.fn();
    const line = () => view.querySelector("[data-drop]")?.getAttribute("data-drop") ?? null;
    fireEvent.pointerDown(grip, { button: 0, pointerId: 1, clientY: 20 });
    expect(document.querySelector("[data-bookmarks-said]")).toHaveTextContent("Dragging Docs");
    fireEvent.pointerMove(grip, { pointerId: 1, clientY: 70 });
    expect(line()).toBe("before");
    expect(view.querySelector('[data-bookmark="b-4"]')?.parentElement).toHaveAttribute("data-drop", "before");
    fireEvent.keyDown(window, { key: "Escape" });
    expect(document.querySelector("[data-bookmarks-said]")).toHaveTextContent("Move of Docs cancelled.");
    expect(line()).toBeNull();
    fireEvent.pointerUp(grip, { pointerId: 1, clientY: 70 });
    expect(writes.filter(([name]) => name === "move")).toEqual([]);
    fireEvent.pointerDown(grip, { button: 0, pointerId: 1, clientY: 20 });
    fireEvent.pointerMove(grip, { pointerId: 1, clientY: 130 });
    expect(line()).toBe("after");
    fireEvent.pointerUp(grip, { pointerId: 1, clientY: 130 });
    await waitFor(() => expect(names()).toEqual(["Work", "News", "Docs"]));
    expect(writes.at(-1)).toEqual(["move", { entry: "b-1" }]);
  });

  it("has no accessibility violations with the grips and the reorder hint", async () => {
    bookmarkApi();
    const { container } = await openTree();
    await expectAccessible(container);
  });

  it("opens a bookmark in a new browser tab outside the desktop app", async () => {
    bookmarkApi();
    const opened = vi.spyOn(window, "open").mockReturnValue(null);
    await openTree();
    fireEvent.click(screen.getByRole("treeitem", { name: "Docs" }));
    expect(opened).toHaveBeenCalledExactlyOnceWith("https://docs.example/", "_blank", "noopener,noreferrer");
    opened.mockRestore();
  });

  it("opens the manager from the section's title", async () => {
    bookmarkApi();
    const user = userEvent.setup();
    await openTree();
    await user.click(screen.getByTitle("Manage bookmarks"));
    expect(await screen.findByRole("list", { name: "Bookmarks and folders" })).toBeVisible();
  });

  it("opens a bookmark in a tab of the built-in browser in the desktop app and shows the panel", async () => {
    bookmarkApi();
    const browser = vi.fn(async () => ({ status: "empty" }));
    Object.defineProperty(window, "heinzelDesktop", { value: { browser }, configurable: true });
    const opened = vi.spyOn(window, "open").mockReturnValue(null);
    const shown = vi.fn();
    const listener = (event: Event) => shown((event as CustomEvent<string>).detail);
    window.addEventListener(MENU_EVENT, listener);
    await openTree();
    fireEvent.click(screen.getByRole("treeitem", { name: "Work" }));
    fireEvent.click(screen.getByRole("treeitem", { name: "Tracker" }));
    expect(opened).not.toHaveBeenCalled(); // no second window
    opened.mockRestore();
    await waitFor(() => expect(shown).toHaveBeenCalledWith("browser-show"));
    expect(browser).toHaveBeenCalledWith({ action: "new-tab", url: "https://tracker.example/" });
    window.removeEventListener(MENU_EVENT, listener);
  });

  it("still shows the panel when every tab is in use", async () => {
    bookmarkApi();
    const browser = vi.fn(async ({ action }: Record<string, unknown>) => {
      if (action === "new-tab") throw new Error("Too many tabs.");
      return { status: "empty" };
    });
    Object.defineProperty(window, "heinzelDesktop", { value: { browser }, configurable: true });
    const shown = vi.fn();
    const listener = (event: Event) => shown((event as CustomEvent<string>).detail);
    window.addEventListener(MENU_EVENT, listener);
    await openTree();
    fireEvent.click(screen.getByRole("treeitem", { name: "Docs" }));
    await waitFor(() => expect(shown).toHaveBeenCalledWith("browser-show"));
    window.removeEventListener(MENU_EVENT, listener);
  });

  it("scrolls a long tree inside its own section", async () => {
    bookmarkApi();
    const { tree } = await openTree();
    expect(tree.className).toContain("max-h-64");
    expect(tree.className).toContain("overflow-y-auto");
  });

  it("keeps the top-level bookmarks as icons in the collapsed rail", async () => {
    bookmarkApi();
    render(
      <Providers client={queryClient()}>
        <MemoryRouter>
          <BookmarkNavigation compact linkClass="rail" />
        </MemoryRouter>
      </Providers>,
    );
    const list = await screen.findByRole("list", { name: "Bookmarks" });
    expect(list.className).toContain("gap-1");
    for (const button of within(list).getAllByRole("button")) expect(button.className).not.toContain("h-auto");
    expect(
      within(list)
        .getAllByRole("button")
        .map((item) => item.getAttribute("aria-label")),
    ).toEqual(["Docs", "News"]);
    expect(screen.queryByRole("tree")).toBeNull();
  });

  it("has hz fetch the missing favicons once, shows each as it arrives, and keeps the globe for the rest", async () => {
    const NEWS = "data:image/png;base64,TkVXUw==";
    const { writes } = bookmarkApi(tree(), {
      "/api/system/bookmark/fetch-favicons": () => ({
        ...tree(),
        favicons: { ...tree().favicons, "https://news.example": NEWS },
      }),
    });
    const { items } = await openTree();
    await waitFor(() => expect(items()[2]?.querySelector('img[data-favicon="image"]')).toHaveAttribute("src", NEWS));
    expect(items()[0]?.querySelector('img[data-favicon="image"]')).toHaveAttribute("src", ICON);
    fireEvent.click(screen.getByRole("treeitem", { name: "Work" }));
    expect(screen.getByRole("treeitem", { name: "Tracker" }).querySelector('[data-favicon="fallback"]')).not.toBeNull();
    // One call for the page: the site that had none stays a globe and is not asked again from here.
    const fetches = () =>
      vi
        .mocked(fetch)
        .mock.calls.filter(([request]) => new URL((request as Request).url).pathname.endsWith("/fetch-favicons"));
    expect(fetches()).toHaveLength(1);
    expect(writes).toEqual([]);
    // Never a request from the browser to a site or a favicon service: only hz's own API.
    for (const [request] of vi.mocked(fetch).mock.calls)
      expect(new URL((request as Request).url).pathname).toMatch(/^\/api\//);
  });

  it("asks hz again for sites beyond the few it fetches per call", async () => {
    const many: SchemaBookmarkList = {
      bookmarks: Array.from({ length: 8 }, (_, index) => ({
        id: `b-${index}`,
        kind: "bookmark",
        title: `Site ${index}`,
        url: `https://s${index}.example/`,
        origin: `https://s${index}.example`,
        parent: null,
        depth: 0,
      })),
      favicons: {},
      restorable: [],
    };
    bookmarkApi(many);
    await openTree();
    const fetches = () =>
      vi
        .mocked(fetch)
        .mock.calls.filter(([request]) => new URL((request as Request).url).pathname.endsWith("/fetch-favicons"));
    await waitFor(() => expect(fetches()).toHaveLength(2));
  });

  it("draws each bookmark row as a navigation row: the same height, gap and touch target", async () => {
    bookmarkApi();
    const { tree, items } = await openTree();
    const main = screen.getByRole("navigation", { name: "Main" });
    const navRow = within(main).getAllByRole("link")[0];
    expect(navRow?.className).toContain("h-(--row)");
    for (const item of items()) {
      expect(item.className).toContain("nav-row");
      expect(item.className).toContain("h-(--row)");
      expect(item.className).not.toMatch(/\bh-(auto|9)\b/);
    }
    expect(tree.className).toContain("gap-0.5");
    expect(navRow?.parentElement?.parentElement?.className).toContain("gap-0.5");
  });

  it("shows no tree when hz has no bookmarks", async () => {
    mockApi({ ...shell });
    renderAt("/");
    await screen.findByRole("navigation", { name: "Main" });
    expect(screen.queryByRole("tree", { name: "Bookmarks" })).toBeNull();
  });
});

describe("the bookmark manager", () => {
  const open = async () => {
    const view = renderAt("/bookmarks");
    const list = await screen.findByRole("list", { name: "Bookmarks and folders" });
    return { ...view, list, rows: () => within(list).getAllByRole("listitem") };
  };

  it("shows the tree indented by folder, with favicons and a fallback icon", async () => {
    bookmarkApi();
    const { container, rows } = await open();
    expect(rows().map((row) => row.dataset.entry)).toEqual(["b-1", "b-2", "b-3", "b-4"]);
    expect(rows()[2]?.style.paddingLeft).toBe("1.75rem");
    expect(rows()[0]?.querySelector('img[data-favicon="image"]')).toHaveAttribute("src", ICON);
    expect(rows()[2]?.querySelector('[data-favicon="fallback"]')).not.toBeNull();
    const opened = vi.spyOn(window, "open").mockReturnValue(null);
    fireEvent.click(within(rows()[2] as HTMLElement).getByRole("button", { name: "Tracker" }));
    expect(opened).toHaveBeenCalledExactlyOnceWith("https://tracker.example/", "_blank", "noopener,noreferrer");
    opened.mockRestore();
    const topBar = container.querySelector("header.workspace-topbar") as HTMLElement;
    expect(within(topBar).getByRole("button", { name: "Bookmarks" })).toBeVisible(); // it names the screen
    await expectAccessible(container);
  });

  it("adds a bookmark from a typed address and a folder by name", async () => {
    const { writes } = bookmarkApi();
    const user = userEvent.setup();
    await open();
    const add = screen.getByRole("button", { name: "Add bookmark" });
    expect(add).toBeDisabled();
    await user.type(screen.getByRole("textbox", { name: "Address of the new bookmark" }), "new.example/page");
    await user.click(add);
    await waitFor(() => expect(writes).toContainEqual(["add", { url: "https://new.example/page" }]));
    await user.type(screen.getByRole("textbox", { name: "Folder name" }), "Reading");
    await user.click(screen.getByRole("button", { name: "New folder" }));
    await waitFor(() => expect(writes).toContainEqual(["folder", { title: "Reading" }]));
    expect(await screen.findByText("Reading", { selector: "li > span" })).toBeVisible();
  });

  it("keeps the mounted folder draft while a refused write falls back to the paired browser", async () => {
    localStorage.setItem("hz.device", "paired-device");
    const refused = { status: 401, body: { error: "refused" } };
    const { calls } = bookmarkApi(tree(), {
      "/api/system/runner/chat/confirm": refused,
      "/api/lifecycle": (request: Request) =>
        request.headers.get("Authorization") === "Bearer paired-device"
          ? { instance: "test-instance", version: "0.9.58" }
          : refused,
    });
    try {
      await open();
      const field = screen.getByRole("textbox", { name: "Folder name" });
      await userEvent.type(field, "Field notes");
      const result = await api.POST("/system/runner/chat/confirm", {
        params: { query: { session: "test", action: "draft-share" } },
      });
      expect(result.response.status).toBe(401);
      expect((await api.GET("/lifecycle")).response.ok).toBe(true);
      expect(screen.getByRole("textbox", { name: "Folder name" })).toBe(field);
      expect(field).toHaveValue("Field notes");
      expect(calls.filter((request) => new URL(request.url).pathname.endsWith("/chat/confirm"))).toHaveLength(1);
      expect(
        calls
          .filter((request) => new URL(request.url).pathname === "/api/lifecycle")
          .map((request) => [request.method, request.headers.get("Authorization")]),
      ).toEqual([
        ["GET", "Bearer test-token"],
        ["GET", "Bearer paired-device"],
      ]);
    } finally {
      sessionStorage.removeItem("hz.token");
      localStorage.removeItem("hz.device");
    }
  });

  it("restores the same folder draft after a failed background read and server restart", async () => {
    vi.stubGlobal("heinzelDesktop", { workspaces: { open: vi.fn(), currentName: async () => "Field Studio" } });
    localStorage.setItem("hz.device", "paired-device");
    let phase: "ready" | "offline" | "restarted" = "ready";
    const unavailable = { status: 503, body: { error: "unavailable" } };
    const refused = { status: 401, body: { error: "refused" } };
    const { calls, writes } = bookmarkApi(tree(), {
      "/api/lifecycle": refused,
      "/api/system/bookmark/list": (request: Request) => {
        if (phase === "offline") return unavailable;
        if (phase === "restarted" && request.headers.get("Authorization") !== "Bearer paired-device") return refused;
        return tree();
      },
    });
    try {
      const { client } = await open();
      const field = screen.getByRole("textbox", { name: "Folder name" });
      await userEvent.type(field, "Field notes");
      phase = "offline";
      await act(async () => {
        await client.refetchQueries({ queryKey: ["system", "bookmark", "list"] });
      });
      await screen.findByText(/Not up to date/);
      expect(field, "a failed read takes nothing away").toBeVisible();
      phase = "restarted";
      const before = calls.length;
      await act(async () => {
        window.dispatchEvent(new Event("hz:workspace-restored"));
      });
      expect(await screen.findByRole("textbox", { name: "Folder name" })).toBe(field);
      expect(field).toHaveValue("Field notes");
      expect(writes).toEqual([]);
      expect(
        calls
          .slice(before)
          .filter((request) => new URL(request.url).pathname.endsWith("/bookmark/list"))
          .map((request) => [request.method, request.headers.get("Authorization")]),
      ).toEqual([
        ["GET", "Bearer test-token"],
        ["GET", "Bearer paired-device"],
      ]);
    } finally {
      sessionStorage.removeItem("hz.token");
      localStorage.removeItem("hz.device");
      Reflect.deleteProperty(window, "heinzelDesktop");
    }
  });

  it("renames an entry in place", async () => {
    const { writes } = bookmarkApi();
    const user = userEvent.setup();
    await open();
    await user.click(screen.getByRole("button", { name: "Rename Work" }));
    const name = screen.getByRole("textbox", { name: "Name" });
    await user.clear(name);
    await user.type(name, "Office");
    await user.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(writes).toContainEqual(["edit", { entry: "b-2", title: "Office" }]));
    expect(await screen.findByText("Office", { selector: "li > span" })).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Rename Docs" }));
    await user.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("textbox", { name: "Name" })).toBeNull();
  });

  it("reorders with the arrow buttons and moves with the folder choice", async () => {
    const { writes } = bookmarkApi();
    const user = userEvent.setup();
    await open();
    expect(screen.getByRole("button", { name: "Move Docs up" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Move News down" })).toBeDisabled();
    await user.click(screen.getByRole("button", { name: "Move News up" }));
    await waitFor(() => expect(writes).toContainEqual(["move", { entry: "b-4", before: "b-2" }]));
    await user.click(screen.getByRole("button", { name: "Move Docs down" }));
    await waitFor(() => expect(writes).toContainEqual(["move", { entry: "b-1", before: "b-4" }]));
    await user.selectOptions(screen.getByRole("combobox", { name: "Folder of Docs" }), "Work");
    await waitFor(() => expect(writes).toContainEqual(["move", { entry: "b-1", parent: "b-2" }]));
    // A folder is never offered itself as its folder.
    expect(
      within(screen.getByRole("combobox", { name: "Folder of Work" })).queryByRole("option", { name: "Work" }),
    ).toBeNull();
  });

  it("moves by drag and drop: into a folder, before a bookmark, to the top level; never onto itself", async () => {
    const { writes } = bookmarkApi();
    const { rows, list } = await open();
    const [docs, work, tracker] = rows() as [HTMLElement, HTMLElement, HTMLElement];
    fireEvent.dragStart(docs);
    expect(fireEvent.dragOver(docs)).toBe(true); // not a place to drop
    expect(fireEvent.dragOver(work)).toBe(false);
    fireEvent.drop(work);
    await waitFor(() => expect(writes).toContainEqual(["move", { entry: "b-1", parent: "b-2" }]));
    fireEvent.dragStart(docs);
    fireEvent.drop(tracker);
    await waitFor(() => expect(writes).toContainEqual(["move", { entry: "b-1", parent: "b-2", before: "b-3" }]));
    fireEvent.dragStart(tracker);
    const top = within(list).getByText("Drop here to move it to the end of the top level");
    expect(fireEvent.dragOver(top)).toBe(false);
    fireEvent.drop(top);
    await waitFor(() => expect(writes).toContainEqual(["move", { entry: "b-3" }]));
    const before = writes.length;
    fireEvent.dragStart(docs);
    fireEvent.drop(docs);
    fireEvent.dragStart(docs);
    fireEvent.dragEnd(docs);
    expect(within(list).queryByText("Drop here to move it to the end of the top level")).toBeNull();
    expect(writes).toHaveLength(before);
  });

  it("keeps a move when an icon answer hz read before it arrives after it", async () => {
    const NEWS = "data:image/png;base64,TkVXUw==";
    let answerIcons: (list: SchemaBookmarkList) => void = () => undefined;
    bookmarkApi(tree(), {
      "/api/system/bookmark/fetch-favicons": () =>
        new Promise<SchemaBookmarkList>((resolve) => {
          answerIcons = resolve;
        }),
      "/api/system/bookmark/move": () => movedList(tree(), "b-1", { parent: "b-2", before: null }),
    });
    const user = userEvent.setup();
    const { rows } = await open();
    const fetches = () =>
      vi
        .mocked(fetch)
        .mock.calls.filter(([request]) => new URL((request as Request).url).pathname.endsWith("/fetch-favicons"));
    await waitFor(() => expect(fetches()).toHaveLength(1));
    await user.selectOptions(screen.getByRole("combobox", { name: "Folder of Docs" }), "Work");
    const moved = ["b-2", "b-3", "b-1", "b-4"];
    await waitFor(() => expect(rows().map((row) => row.dataset.entry)).toEqual(moved));
    // The icons hz fetched meanwhile come with the tree as it was before the move: only the icons are taken.
    act(() => answerIcons({ ...tree(), favicons: { ...tree().favicons, "https://news.example": NEWS } }));
    await waitFor(() => expect(rows()[3]?.querySelector('img[data-favicon="image"]')).toHaveAttribute("src", NEWS));
    expect(rows().map((row) => row.dataset.entry)).toEqual(moved);
    expect(rows()[2]?.style.paddingLeft).toBe("1.75rem");
  });

  it("removes with an undo that restores the entry", async () => {
    const { writes } = bookmarkApi();
    const user = userEvent.setup();
    await open();
    await user.click(screen.getByRole("button", { name: "Remove News" }));
    // The shell keeps an empty live region of its own, so the note is found by its words.
    const note = (await screen.findByText("Removed “News”.")).closest<HTMLElement>('[role="status"]') as HTMLElement;
    expect(note).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Remove News" })).toBeNull();
    await user.click(within(note).getByRole("button", { name: "Undo" }));
    await waitFor(() => expect(writes).toContainEqual(["restore", { entry: "b-4" }]));
    expect(await screen.findByRole("button", { name: "Remove News" })).toBeVisible();
    expect(screen.queryByText("Removed “News”.")).toBeNull();
  });

  it("says so when there are none, and shows what hz answered when a change is refused", async () => {
    bookmarkApi(
      { bookmarks: [], favicons: {}, restorable: [] },
      { "/api/system/bookmark/folder": { status: 400, body: { error: "Folders nest at most 8 deep." } } },
    );
    const user = userEvent.setup();
    renderAt("/bookmarks");
    expect(await screen.findByText(/No bookmarks yet/)).toBeVisible();
    await user.type(screen.getByRole("textbox", { name: "Folder name" }), "Deep");
    await user.click(screen.getByRole("button", { name: "New folder" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Folders nest at most 8 deep.");
  });
});

function Bar(props: { url?: string; title?: string; tabs?: { url: string; favicon?: string | null }[] }) {
  const slot = document.getElementById("slot");
  return <BookmarkBar slot={slot} url={props.url} title={props.title ?? ""} tabs={props.tabs ?? []} />;
}
describe("the star in the address bar", () => {
  const show = (props: Parameters<typeof Bar>[0]) => {
    sessionStorage.setItem("hz.token", "test-token");
    const host = document.createElement("div");
    host.id = "slot";
    document.body.append(host);
    const view = render(
      <Providers client={queryClient()}>
        <MemoryRouter>
          <Bar {...props} />
        </MemoryRouter>
      </Providers>,
    );
    return { ...view, done: () => host.remove() };
  };

  it("adds the shown page with its title, then offers name, folder and remove", async () => {
    const { writes } = bookmarkApi();
    const user = userEvent.setup();
    const view = show({ url: "https://new.example/", title: "New page" });
    const star = await screen.findByRole("button", { name: "Bookmark this page" });
    expect(star).toHaveAttribute("aria-pressed", "false");
    await user.click(star);
    await waitFor(() => expect(writes).toContainEqual(["add", { url: "https://new.example/", title: "New page" }]));
    const edit = await screen.findByRole("form", { name: "Edit bookmark" });
    expect(screen.getByRole("button", { name: "Edit this bookmark" })).toHaveAttribute("aria-pressed", "true");
    const name = within(edit).getByRole("textbox", { name: "Name" });
    await waitFor(() => expect(name).toHaveValue("New page"));
    await user.clear(name);
    await user.type(name, "Mine");
    await user.selectOptions(within(edit).getByRole("combobox", { name: "Folder" }), "Work");
    await waitFor(() => expect(writes).toContainEqual(["edit", { entry: "b-9", title: "Mine" }]));
    expect(writes).toContainEqual(["move", { entry: "b-9", parent: "b-2" }]);
    expect(within(edit).getByRole("button", { name: "Manage bookmarks" })).toBeVisible();
    await user.click(within(edit).getByRole("button", { name: "Remove" }));
    await waitFor(() => expect(writes).toContainEqual(["remove", { entry: "b-9" }]));
    await waitFor(() => expect(screen.queryByRole("form", { name: "Edit bookmark" })).toBeNull());
    expect(screen.getByRole("button", { name: "Bookmark this page" })).toBeVisible();
    view.done();
  });

  it("opens and closes the editor of a page that is bookmarked already", async () => {
    bookmarkApi();
    const user = userEvent.setup();
    const view = show({ url: "https://docs.example/", title: "Docs" });
    const star = await screen.findByRole("button", { name: "Edit this bookmark" });
    await user.click(star);
    await user.click(within(screen.getByRole("form", { name: "Edit bookmark" })).getByRole("button", { name: "Done" }));
    expect(screen.queryByRole("form", { name: "Edit bookmark" })).toBeNull();
    view.done();
  });

  it("stars only an HTTPS page", async () => {
    bookmarkApi();
    const view = show({ url: "about:blank" });
    expect(await screen.findByRole("button", { name: "Bookmark this page" })).toBeDisabled();
    view.done();
  });

  it("hands hz the icon a bookmarked site showed, once per icon, and none for other sites", async () => {
    const { writes } = bookmarkApi();
    const other = "data:image/png;base64,iVBORw0KGgoAAAA=";
    const view = show({
      url: "https://news.example/",
      tabs: [
        { url: "https://news.example/today", favicon: other },
        { url: "https://docs.example/", favicon: ICON }, // hz has this one already
        { url: "https://elsewhere.example/", favicon: other }, // not bookmarked
        { url: "https://tracker.example/", favicon: null },
      ],
    });
    await waitFor(() => expect(writes).toContainEqual(["favicon", { origin: "https://news.example", image: other }]));
    view.rerender(
      <Providers client={queryClient()}>
        <MemoryRouter>
          <Bar url="https://news.example/" tabs={[{ url: "https://news.example/today", favicon: other }]} />
        </MemoryRouter>
      </Providers>,
    );
    await screen.findByRole("button", { name: "Edit this bookmark" });
    expect(writes.filter(([name]) => name === "favicon")).toHaveLength(1);
    view.done();
  });
});

describe("a favicon", () => {
  it("draws only a small data image, and the fallback for anything else or a broken one", () => {
    const { container, rerender } = render(<Favicon image="https://icons.example/x.png" />);
    expect(container.querySelector('[data-favicon="fallback"]')).not.toBeNull();
    rerender(<Favicon image="data:text/html;base64,PHN2Zy8+" />);
    expect(container.querySelector("img")).toBeNull();
    rerender(<Favicon image="data:image/svg+xml;base64,PHN2Zy8+" />);
    expect(container.querySelector("img")).toHaveAttribute("src", "data:image/svg+xml;base64,PHN2Zy8+");
    rerender(<Favicon image={ICON} />);
    const image = container.querySelector("img") as HTMLImageElement;
    expect(image).toHaveAttribute("src", ICON);
    fireEvent.error(image);
    expect(container.querySelector('[data-favicon="fallback"]')).not.toBeNull();
  });
});
