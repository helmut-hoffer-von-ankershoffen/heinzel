import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Providers, queryClient } from "@/app/providers";
import { expectAccessible } from "@/test/render";
import { SaveOnClickSettings } from "./SaveOnClickSettings";

const listed = (on: boolean) => [
  {
    plugin: "heinzel-example",
    on,
    actions: [
      { id: "example:save-note", title: "Save a note.", command: "hz example save-note", saves: on },
      { id: "example:keep-draft", title: "Keep a draft.", command: "hz example keep-draft", saves: false },
    ],
  },
];

describe("a plugin's save-on-click settings (ADR 0186)", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("says in plain words which actions save on click, and its switch turns that off", async () => {
    const writes: unknown[] = [];
    let on = true;
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: Request) => {
        if (input.method === "POST") {
          writes.push(await input.json());
          on = false;
        }
        return Response.json(listed(on));
      }),
    );
    const { container } = render(
      <Providers client={queryClient()}>
        <SaveOnClickSettings plugin="heinzel-example" title="Example" />
      </Providers>,
    );
    const section = await screen.findByTestId("save-on-click");
    expect(section).toHaveTextContent("Save a note.Saves when you click");
    expect(section).toHaveTextContent("Keep a draft.Asks once first");
    const toggle = screen.getByRole("switch", { name: "Save on click: Example" });
    expect(toggle).toHaveAttribute("aria-checked", "true");
    await expectAccessible(container);
    await userEvent.click(toggle);
    await waitFor(() => expect(toggle).toHaveAttribute("aria-checked", "false"));
    expect(writes).toEqual([{ plugin: "heinzel-example", state: "off" }]);
    expect(section).toHaveTextContent("Save a note.Asks every time");
  });

  it("shows nothing for a plugin that marks no action", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => Response.json(listed(true))),
    );
    const { container } = render(
      <Providers client={queryClient()}>
        <SaveOnClickSettings plugin="heinzel-other" title="Other" />
      </Providers>,
    );
    await waitFor(() => expect(vi.mocked(fetch)).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();
  });
});
