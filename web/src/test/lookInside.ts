// What a person does to reach something inside the Heinzel of a chat: "Look inside", then the tab and the line there.
import { fireEvent, screen, within } from "@testing-library/react";

type Tab = "Now" | "Done" | "Crew" | "Customize";

/** Open "Inside NAME" beside its chat, if it isn't open, at one of its tabs. */
export async function openInside(tab: Tab): Promise<HTMLElement> {
  const open = await screen.findByRole("button", { name: "Look inside" });
  if (open.getAttribute("aria-expanded") !== "true") fireEvent.click(open);
  const view = await screen.findByRole("complementary", { name: /^Inside / });
  fireEvent.click(await within(view).findByRole("tab", { name: tab }));
  return view;
}

/** Press a line there. */
export async function lookInside(tab: Tab, line: string | RegExp): Promise<HTMLElement> {
  const view = await openInside(tab);
  const pressed = await within(view).findByRole("button", { name: line });
  fireEvent.click(pressed);
  return pressed;
}

/** The search of a chat, from the menu at its Heinzel's name. */
export async function searchThisChat(): Promise<HTMLElement> {
  const name = await screen.findByRole("button", { name: /Switch Heinzel$/ });
  fireEvent.click(name);
  fireEvent.click(await screen.findByRole("button", { name: "Search this chat" }));
  return name;
}
