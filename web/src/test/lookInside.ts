// What a person does to reach something in the side panel of a chat: "Look inside", then the line there.
import { fireEvent, screen, within } from "@testing-library/react";

type Line = "Search this chat" | "Everything it did here" | "Check in every five minutes" | "For programmers";

/** Press a line of the side panel, which opens for it if it isn't open. */
export async function lookInside(line: Line | RegExp): Promise<HTMLElement> {
  const open = await screen.findByRole("button", { name: "Look inside" });
  if (open.getAttribute("aria-expanded") !== "true") fireEvent.click(open);
  const panel = await screen.findByRole("complementary", { name: /^Inside / });
  const pressed = await within(panel).findByRole("button", { name: line });
  fireEvent.click(pressed);
  return pressed;
}
