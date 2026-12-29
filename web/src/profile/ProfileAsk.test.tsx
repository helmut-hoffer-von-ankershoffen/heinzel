// The card a Heinzel leaves when it wants to write into the profile of its person.
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it } from "vitest";
import { JobAsks } from "@/heinzel/jobs/JobAsks";
import { posted, renderPage } from "@/test/heinzelPage";
import { ask, cardDone, heinzelJobs, pip } from "@/test/jobs";
import { expectAccessible, mockApi } from "@/test/render";

const came = cardDone({ about: "profile", says: "your profile, for every Heinzel" });

it("shows the text as it would be beside the one of today, and a yes covers exactly that", async () => {
  const profile = { before: "Short answers.", after: "Long answers.", saw: "v-1" };
  const wanted = ask({ access: null, profile, why: "" });
  let now = heinzelJobs({ asks: [wanted] });
  const { calls } = mockApi({
    "/api/heinzel/jobs": () => now,
    "/api/heinzel/answer-ask": () => {
      now = heinzelJobs({ done: [came] });
      return now;
    },
  });
  const { container } = renderPage(<JobAsks sessionId={pip} name="Pip" look={{}} />);
  const card = await screen.findByRole("region", { name: "Shall this go into your profile?" });
  expect(card).toHaveTextContent("Every Heinzel goes by your profile, not only this one.");
  expect(card).toHaveTextContent("Long answers.");
  expect(card).toHaveTextContent("Short answers.");
  await expectAccessible(container);
  await userEvent.click(within(card).getByRole("button", { name: "Yes, save it" }));
  expect(await screen.findByText(/^It is in your profile\./)).toBeVisible();
  const [press] = posted(calls, "/heinzel/answer-ask");
  expect(await press?.json()).toMatchObject({ digest: wanted.digest });
});

it("says before and after the yes that no Heinzel goes by a profile that is switched off", async () => {
  const profile = { before: "", after: "Long answers.", saw: "" };
  let now = heinzelJobs({ asks: [ask({ access: null, profile, why: "" })] });
  mockApi({
    "/api/heinzel/person-profile": { text: "", on: false },
    "/api/heinzel/jobs": () => now,
    "/api/heinzel/answer-ask": () => {
      now = heinzelJobs({ done: [came] });
      return now;
    },
  });
  renderPage(<JobAsks sessionId={pip} name="Pip" look={{}} />);
  const card = await screen.findByRole("region", { name: "Shall this go into your profile?" });
  expect(await within(card).findByText(/your profile is switched off: no Heinzel goes by it now/)).toBeVisible();
  expect(card).not.toHaveTextContent("Every Heinzel goes by your profile");
  await userEvent.click(within(card).getByRole("button", { name: "Yes, save it" }));
  expect(await screen.findByText(/^It is in your profile\. Your profile is switched off/)).toBeVisible();
});
