import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it } from "vitest";
import { Providers, queryClient } from "@/app/providers";
import { mockApi } from "@/test/render";
import { SummedLine, summedAt } from "./SummedLine";

const said = (seq: number, role: string, id = `m${seq}`) => ({ id, role, seq });
const talk = [
  said(1, "user"),
  said(3, "assistant"),
  said(5, "user"),
  said(8, "user"),
  said(9, "assistant"), // the answer to 5 came after the next question
  said(11, "assistant"),
];

it("stands before the first message that is not summed up, and only where the end of that part is in sight", () => {
  const none = new Set<string>();
  expect(summedAt(talk, 1, none)).toBe(2);
  expect(summedAt(talk, 5, none)).toBe(3);
  expect(summedAt(talk, 5, new Set(["m8"]))).toBe(-1);
  expect(summedAt(talk, 8, none)).toBe(-1);
  expect(summedAt(talk.slice(2), 1, none)).toBe(-1); // an older page has it
  expect(summedAt(talk, 0, none)).toBe(-1);
  expect(summedAt(talk, undefined, none)).toBe(-1); // an older hz does not say
});

it("opens the summary with the days it covers, and closes it again", async () => {
  const kept = { session_id: "s1", text: "Open:\n- Emil paints the gate.", messages: 12, incomplete: false, added: [] };
  const { calls } = mockApi({
    "/api/heinzel/chat-summary": { ...kept, at: "2024-03-05T09:12:00Z", since: "2024-03-04", until: "2024-03-05" },
  });
  const user = userEvent.setup();
  render(
    <Providers client={queryClient()}>
      <SummedLine sessionId="s1" name="Helmi" at="2024-03-05T09:12:00Z" />
    </Providers>,
  );
  const line = screen.getByRole("button", { name: "Earlier part summed up" });
  expect(calls).toHaveLength(0); // nothing is read before it is asked for
  await user.click(line);
  expect(await screen.findByText("Emil paints the gate.")).toBeInTheDocument();
  expect(screen.getByText("Monday 4 March 2024 – Tuesday 5 March 2024")).toBeInTheDocument();
  await user.click(line);
  expect(screen.queryByText("Emil paints the gate.")).not.toBeInTheDocument();
});
