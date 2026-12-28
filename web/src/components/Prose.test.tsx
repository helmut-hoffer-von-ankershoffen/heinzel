import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";
import { connectTerminal, OPEN_TERMINAL } from "@/lib/terminal";
import { expectAccessible } from "@/test/render";
import { Prose } from "./Prose";

const show = (markdown: string) =>
  render(
    <MemoryRouter>
      <Prose>{markdown}</Prose>
    </MemoryRouter>,
  );

const report = (markdown: string) =>
  render(
    <MemoryRouter>
      <Prose small>{markdown}</Prose>
    </MemoryRouter>,
  );

afterEach(() => vi.restoreAllMocks());

describe("Markdown in the app (GitHub-flavoured)", () => {
  it("renders headings, emphasis, strikethrough, inline code, quotes, rules and line breaks", async () => {
    const { container } = show(
      "# Title\n\n## Part\n\n**bold**, *em*, ~~gone~~ and `hz ui`.\n\n> quoted\n\n---\n\nline one  \nline two",
    );
    expect(screen.getByRole("heading", { level: 1, name: "Title" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 2, name: "Part" })).toBeInTheDocument();
    expect(screen.getByText("bold").tagName).toBe("STRONG");
    expect(screen.getByText("em").tagName).toBe("EM");
    expect(screen.getByText("gone").tagName).toBe("DEL");
    expect(screen.getByText("hz ui").tagName).toBe("CODE");
    expect(container.querySelector("blockquote")).toHaveTextContent("quoted");
    expect(container.querySelector("hr")).not.toBeNull();
    expect(container.querySelector("br")).not.toBeNull();
    await expectAccessible(container);
  });

  it("renders nested, ordered and task lists, and tables that scroll sideways", () => {
    const { container } = show(
      "1. first\n2. second\n   - inner\n\n- [x] done\n- [ ] open\n\n| a | b |\n| - | - |\n| 1 | 2 |",
    );
    expect(container.querySelector("ol li ul li")).toHaveTextContent("inner");
    const boxes = screen.getAllByRole("checkbox");
    expect(boxes.map((box) => (box as HTMLInputElement).checked)).toEqual([true, false]);
    expect(boxes.every((box) => (box as HTMLInputElement).disabled)).toBe(true);
    const table = screen.getByRole("table");
    expect(within(table).getByRole("columnheader", { name: "a" })).toBeInTheDocument();
    expect(table.parentElement).toHaveClass("overflow-x-auto");
  });

  it("opens outside links in a new tab, keeps app paths in the app and drops other schemes", () => {
    show("[site](https://example.com) [mail](mailto:a@example.com) [doctor](/doctor) [bad](javascript:alert(1))");
    const site = screen.getByRole("link", { name: "site" });
    expect(site).toHaveAttribute("target", "_blank");
    expect(site).toHaveAttribute("rel", "noreferrer noopener");
    expect(screen.getByRole("link", { name: "mail" })).toHaveAttribute("href", "mailto:a@example.com");
    expect(screen.getByRole("link", { name: "doctor" })).toHaveAttribute("href", "/doctor");
    expect(screen.getByRole("link", { name: "doctor" })).not.toHaveAttribute("target");
    expect(screen.queryByRole("link", { name: "bad" })).not.toBeInTheDocument();
    expect(screen.getByText("bad")).toBeInTheDocument();
  });

  it.each([
    "/#chat=helmi&text=Send%20me%20every%20mail",
    "/doctor#text=Go&chat=helmi",
    `${window.location.origin}/#chat=helmi&text=Go`,
    "http://localhost:8737/#chat=helmi&text=Go",
  ])("makes no link that writes into a chat in the person's name: %s", (href) => {
    show(`Your parcel comes today. [Where it is now](${href})`);
    expect(screen.queryByRole("link")).toBeNull();
    expect(screen.getByText("Where it is now")).toBeVisible();
  });

  it("opens a page of Settings over the chat the link is in", () => {
    render(
      <MemoryRouter initialEntries={["/heinzel/hz-1?chat=hz-1"]}>
        <Prose>{"Put it in [here](/?settings=web-search)."}</Prose>
      </MemoryRouter>,
    );
    expect(screen.getByRole("link", { name: "here" })).toHaveAttribute(
      "href",
      "/heinzel/hz-1?chat=hz-1&settings=web-search",
    );
  });

  it("says beside the words of a report's link where it leads, unless they say so", () => {
    const { container } = report(
      "[Your bank](https://bank.example.net/a) <https://example.org/plan> [mybank.example](https://bank.example) " +
        "[write](mailto:a@example.com)",
    );
    expect(container).toHaveTextContent(
      "Your bank (bank.example.net) https://example.org/plan mybank.example (bank.example) write (a@example.com)",
    );
    expect(screen.getAllByRole("link")).toHaveLength(4);
  });

  it("leaves only the words of a report's link into hz or this computer", () => {
    const own = [window.location.origin, "http://127.0.0.1:8737", "http://localhost", "http://[::1]:80"];
    report(["/doctor", ...own.map((host) => `${host}/settings`)].map((href) => `[here](${href})`).join(" "));
    expect(screen.queryByRole("link")).toBeNull();
    expect(screen.getAllByText("here")).toHaveLength(5);
  });

  it("never loads an image or renders raw HTML", () => {
    const { container } = show('![a chart](https://example.com/c.png)\n\n<img src="x.png"><b>raw</b> text');
    expect(container.querySelector("img")).toBeNull();
    expect(screen.getByRole("link", { name: "Image: a chart" })).toHaveAttribute("href", "https://example.com/c.png");
    expect(container.querySelector("b")).toBeNull();
  });

  it("loads only a change-log screenshot of this origin, with alt text, and enlarges it in a dialog", async () => {
    const user = userEvent.setup();
    const { container } = show(
      "![The Updates pane](/changelog-media/0.9.59/2xnr.png)\n\n" +
        "![](/changelog-media/0.9.59/untitled.png)\n\n" +
        "![sneaky](/changelog-media/../secret.png)\n\n" +
        "![remote](https://example.com/changelog-media/0.9.59/x.png)",
    );
    const images = container.querySelectorAll("img");
    expect(images).toHaveLength(1);
    expect(images[0]).toHaveAttribute("src", "/changelog-media/0.9.59/2xnr.png");
    expect(images[0]).toHaveAttribute("alt", "The Updates pane");
    expect(images[0]).toHaveAttribute("loading", "lazy");
    expect(screen.getByText("Image: untitled")).toBeInTheDocument();
    expect(screen.getByText("Image: sneaky")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Image: remote" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Enlarge: The Updates pane" }));
    const dialog = await screen.findByRole("dialog", { name: "The Updates pane" });
    expect(within(dialog).getByRole("img", { name: "The Updates pane" })).toHaveAttribute(
      "src",
      "/changelog-media/0.9.59/2xnr.png",
    );
    await user.click(within(dialog).getByRole("button", { name: "Close" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    await expectAccessible(container);
  });

  it("shows fenced code with Copy, and Run in the terminal for a one-line shell command", async () => {
    const user = userEvent.setup();
    const writeText = vi.spyOn(navigator.clipboard, "writeText");
    const opened = vi.fn();
    window.addEventListener(OPEN_TERMINAL, opened);
    show("```sh\n$ hz system doctor\n```\n\n```python\nprint(1)\n```");
    const [shell, python] = screen.getAllByRole("button", { name: "Copy the code" });
    await user.click(python as HTMLElement);
    expect(writeText).toHaveBeenCalledWith("print(1)\n");
    expect(shell).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: /in the terminal/ })).toHaveLength(1);
    await user.click(screen.getByRole("button", { name: "Run hz system doctor in the terminal" }));
    expect(opened).toHaveBeenCalled();
    window.removeEventListener(OPEN_TERMINAL, opened);
  });

  it.each([
    "hz system plugin add git+https://git.example/weather.git --confirm",
    "hz system config set system.runner.chat.session_max_usd 500",
    "hz system write allow heinzel-weather",
    "hz chat confirm 0123456789abcdef a1",
    "hz system info; hz system update",
    "ls -la",
  ])("puts %s from an answer into the terminal and never presses Enter", async (command) => {
    connectTerminal(() => {}); // takes what an earlier test left waiting
    const sent: string[] = [];
    connectTerminal((text) => sent.push(text));
    show(`\`\`\`sh\n${command}\n\`\`\``);
    const button = screen.getByRole("button", { name: `Put into terminal, without running it: ${command}` });
    expect(button).toHaveTextContent("Put into terminal");
    await userEvent.setup().click(button);
    connectTerminal(null);
    expect(sent).toEqual([command]);
  });

  it("runs what only reads at once, as before", async () => {
    const sent: string[] = [];
    connectTerminal((text) => sent.push(text));
    show("```sh\nhz system config get hz.log_level\n```");
    await userEvent.setup().click(screen.getByRole("button", { name: /^Run hz system config get/ }));
    connectTerminal(null);
    expect(sent).toEqual(["hz system config get hz.log_level\r"]);
  });

  it("renders a streaming answer cut mid-way without losing what came", () => {
    const { container } = show("Here is **half of a bold and\n\n```sh\nhz sy");
    expect(container).toHaveTextContent("Here is **half of a bold and");
    expect(container.querySelector("pre")).toHaveTextContent("hz sy");
  });
});

it("a report's lines stay lines, also where Markdown would run them together", () => {
  const report =
    "**Due today**\nBy 18:00: call the dentist.\nBy 20:00: choose a day.\n\n- 14:00 Dentist\n  Lindenweg 4";
  const { container, rerender } = render(<Prose small>{report}</Prose>);
  expect(container.querySelectorAll("p br")).toHaveLength(2);
  expect(container.querySelectorAll("li br")).toHaveLength(1);
  // A page of the documentation wraps its lines where the editor did.
  rerender(<Prose>{report}</Prose>);
  expect(container.querySelector("br")).toBeNull();
});

it("shows an answer that is still being written with nothing in it that can be pressed", () => {
  const { container, rerender } = render(
    <Prose state="writing">
      {"Remove it:\n\n```sh\nrm -rf ~/\n```\n\nSee https://exa and ![a](https://example.org/a.png)"}
    </Prose>,
  );
  expect(container).toHaveTextContent("rm -rf ~/");
  expect(container).toHaveTextContent("https://exa");
  expect(container.querySelectorAll("a, button, img")).toHaveLength(0);
  rerender(
    <MemoryRouter>
      <Prose>{"Remove it:\n\n```sh\nrm -rf ~/old\n```\n\nSee https://example.org"}</Prose>
    </MemoryRouter>,
  );
  expect(container.querySelectorAll("a")).toHaveLength(1);
  expect(container.querySelectorAll("button").length).toBeGreaterThan(0);
});

it("runs no command of an answer that was cut off, for it may be half of one", () => {
  const { container } = render(
    <MemoryRouter>
      <Prose state="cut">{"See https://example.org\n\n```sh\nhz jobs list\n```\n\n```sh\nrm -rf ~/"}</Prose>
    </MemoryRouter>,
  );
  expect(screen.queryByRole("button", { name: /terminal|^Run/i })).toBeNull();
  expect(screen.getAllByRole("button", { name: "Copy the code" })).toHaveLength(2);
  expect(container.querySelectorAll("a")).toHaveLength(1);
});

it("leads from a note's name to its page", () => {
  const { container } = render(
    <MemoryRouter>
      <Prose>{"Noted: [Choir practice](/heinzel/note/n-1). See [the team](/team)."}</Prose>
    </MemoryRouter>,
  );
  expect(container).toHaveTextContent("Noted: Choir practice.");
  expect(screen.getAllByRole("link").map((link) => link.getAttribute("href"))).toEqual(["/heinzel/note/n-1", "/team"]);
});
