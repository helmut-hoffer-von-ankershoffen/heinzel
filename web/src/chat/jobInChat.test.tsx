// A Heinzel's jobs in its chat (ADR 0194): a run is one quiet line with the report below it, and what it asks is a card
// that takes one press.
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it } from "vitest";
import { keys } from "@/api/keys";
import { queryClient } from "@/app/providers";
import { dataRights } from "@/test/dataRights";
import { shell } from "@/test/fixtures";
import { posted, sessionId } from "@/test/heinzelPage";
import { ask, heinzelJobs, job, run, view } from "@/test/jobs";
import { expectAccessible, mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";

const TASK = "Look whether the blog is well.";
const began = (more: object) => ({
  run_id: "run-blog-0001",
  job_id: "job-blog-0001",
  title: "Look after the blog",
  meant_for: "2026-03-04T06:25:00Z",
  outcome: "done",
  ...more,
});
const chat = (jobRun: object, report = "The blog is well.") => [
  {
    id: "message-1",
    seq: 1,
    role: "user",
    text: TASK,
    status: "completed",
    at: "2026-03-04T06:25:04Z",
    job_run: began(jobRun),
  },
  ...(report ? [{ id: "r", seq: 2, role: "assistant", turn_id: "t", text: report, status: "completed" }] : []),
];
const base = (messages: object[], more: Record<string, unknown> = {}) => ({
  ...shell,
  "/api/heinzel/session": { session_id: sessionId, heinzel_id: sessionId, name: "Pip", messages },
  "/api/system/runner/chat/heinzel-actions": () => [],
  ...dataRights(sessionId),
  ...more,
});

beforeEach(() => {
  localStorage.clear();
  sessionStorage.setItem("hz.token", "test-token");
});

it("shows a run as one line with the time in the workspace's zone, and the report below", async () => {
  mockApi(base(chat({})));
  renderAt(`/heinzel?chat=${sessionId}`);
  expect(await screen.findByText("Look after the blog, 07:25")).toBeInTheDocument();
  expect(screen.getByText("The blog is well.")).toBeInTheDocument();
  expect(screen.queryByText(TASK)).not.toBeInTheDocument();
});

it("says that the person asked for a run, and why one gave no report", async () => {
  mockApi(
    base(chat({ meant_for: null, outcome: "failed" }, ""), {
      "/api/heinzel/job-run": run({ outcome: "failed", reason: "The folder is not there any more.", report: "" }),
    }),
  );
  renderAt(`/heinzel?chat=${sessionId}`);
  expect(await screen.findByText("The folder is not there any more.")).toBeInTheDocument();
  expect(document.querySelector("[data-job-run=failed]")).toHaveTextContent(/^Look after the blog, because you asked/);
});

it("shows a run in the open chat as soon as the background service has done it", async () => {
  let ran = false;
  mockApi(
    base([], {
      "/api/heinzel/session": () => ({
        session_id: sessionId,
        heinzel_id: sessionId,
        name: "Pip",
        messages: ran ? chat({}) : [],
      }),
      "/api/heinzel/jobs": () => heinzelJobs({ session_id: sessionId, jobs: [view({ last_run: ran ? run() : null })] }),
    }),
  );
  const client = queryClient();
  renderAt(`/heinzel?chat=${sessionId}`, client);
  await waitFor(() => expect(client.getQueryData(keys.heinzel.jobs(sessionId))).toBeDefined());
  expect(screen.queryByText("The blog is well.")).not.toBeInTheDocument();
  ran = true;
  await client.invalidateQueries({ queryKey: keys.heinzel.jobs(sessionId) }); // as its own clock does
  expect(await screen.findByText("The blog is well.")).toBeInTheDocument();
  expect(screen.getByText("Look after the blog, 07:25")).toBeInTheDocument();
});

it("says once why a run failed, where hz answered it", async () => {
  const why = "This run did not get done: The folder is not there any more.";
  mockApi(
    base(chat({ outcome: "failed" }, why), {
      "/api/heinzel/job-run": run({ outcome: "failed", reason: "The folder is not there any more.", report: "" }),
    }),
  );
  renderAt(`/heinzel?chat=${sessionId}`);
  expect(await screen.findByText(why)).toBeInTheDocument();
  expect(document.querySelector("[data-job-run=failed]")).toHaveTextContent(/^Look after the blog, 07:25$/);
});

it("takes a yes in the chat and offers a first try", async () => {
  const wish = ask({ session_id: sessionId });
  let now = heinzelJobs({ session_id: sessionId, asks: [wish] });
  const { calls } = mockApi(
    base([{ id: "r", seq: 1, role: "assistant", turn_id: "t", text: "May I?", status: "completed" }], {
      "/api/heinzel/jobs": () => now,
      "/api/heinzel/answer-ask": () => {
        now = heinzelJobs({ session_id: sessionId, jobs: [view({ job: job() })] });
        return now;
      },
    }),
  );
  renderAt(`/heinzel?chat=${sessionId}`);
  const card = await screen.findByRole("region", { name: "Pip wants a job: Look after the blog" });
  await expectAccessible(card);
  await userEvent.click(within(card).getByRole("button", { name: "Yes, do this" }));
  expect(await screen.findByText(/^Look after the blog is on\./)).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Try it now" })).toBeInTheDocument();
  await waitFor(() => expect(posted(calls, "/heinzel/answer-ask")).toHaveLength(1));
  expect(await posted(calls, "/heinzel/answer-ask")[0]?.json()).toEqual({
    session_id: sessionId,
    ask_id: wish.ask_id,
    digest: wish.digest,
    yes: true,
  });
});
