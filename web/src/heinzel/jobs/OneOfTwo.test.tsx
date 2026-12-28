// Two mailboxes serve mail and one is in trouble: the other is still offered, and both are named (ADR 0200).
import { screen } from "@testing-library/react";
import { expect, it } from "vitest";
import { dataRights } from "@/test/dataRights";
import { renderPage } from "@/test/heinzelPage";
import { heinzelJobs, pip, reads } from "@/test/jobs";
import { mockApi } from "@/test/render";
import { AccessSection } from "./AccessSection";
import { MayFacts } from "./Facts";
import type { HeinzelJobs } from "./types";

type Source = NonNullable<HeinzelJobs["sources"]>[number];
const GONE = "Mailbox can't be reached for your mail. Look in Settings.";
const OUT = "You are not signed in to Mailbox. Sign in there in Settings.";
const mail = (more: Partial<Source>): Source => ({
  data: "mail",
  provider: "google",
  beside: [],
  accounts: [],
  others: [],
  problem: "",
  partly: "",
  ...more,
});

it("names the connector that is read while the other one is not there", async () => {
  mockApi({ "/api/org/calendars": { provider: "google", read: [], switched_off: [], problem: "" } });
  renderPage(
    <ul>
      <MayFacts may={[{ kind: "read", data: "mail", answers: false }]} sources={[mail({ partly: GONE })]} />
    </ul>,
  );
  expect(await screen.findByText(GONE)).toBeVisible();
  expect(screen.getByText("Reads your mail: Google")).toBeVisible();
});

it("names every account of a connector that reads several", async () => {
  mockApi({});
  const source = mail({ accounts: ["Work", "Family", "Choir"], partly: "You are not signed in to Choir." });
  renderPage(
    <ul>
      <MayFacts may={[{ kind: "read", data: "mail", answers: false }]} sources={[source]} />
    </ul>,
  );
  expect(await screen.findByText("Reads your mail: Work, Family and Choir")).toBeVisible();
  expect(screen.getByText("You are not signed in to Choir.")).toBeVisible();
});

it.each([
  ["not there", mail({ partly: GONE })],
  ["signed out", mail({ beside: ["imap"], partly: OUT })],
])("still offers mail while one of two mailboxes is %s", async (_, source) => {
  mockApi({
    ...dataRights(pip, {}),
    "/api/org/calendars": { provider: "google", read: ["Ada"], switched_off: [], problem: "" },
    "/api/heinzel/jobs": () =>
      heinzelJobs({ access: reads("calendar"), readable: ["calendar", "mail"], sources: [source] }),
  });
  renderPage(<AccessSection sessionId={pip} name="Pip" retired={false} />);
  await screen.findByRole("list", { name: /works by itself$/ });
  expect(screen.queryByText(/^To let Pip read .*your mail/)).not.toBeInTheDocument();
  expect(screen.getByText("Your mail")).toBeVisible();
});
