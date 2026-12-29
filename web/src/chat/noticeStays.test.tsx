import { act, render, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { expect, it } from "vitest";
import { Providers, queryClient } from "@/app/providers";
import { DataQuestions } from "@/chat/DataQuestions";
import { HeinzelActions } from "@/chat/HeinzelActions";
import { SearchQuestion } from "@/chat/SearchQuestion";
import { JobAsks } from "@/heinzel/jobs/JobAsks";
import { pip } from "@/test/jobs";
import { mockApi } from "@/test/render";

const same = { sessionId: pip, name: "Pip" };
const parts: [string, string, ReactNode][] = [
  ["what it asks", "/api/heinzel/jobs", <JobAsks key="1" {...same} look={{}} />],
  ["what it proposed", "/api/system/runner/chat/heinzel-actions", <HeinzelActions key="2" {...same} refresh="1" />],
  [
    "about data",
    "/api/heinzel/data-rights",
    <DataQuestions key="3" {...same} newest="1" busy={false} onGoOn={() => {}} />,
  ],
  [
    "about a search",
    "/api/heinzel/web-searches",
    <SearchQuestion key="4" {...same} newest="1" busy={false} onGoOn={() => {}} />,
  ],
];

it.each(parts)(
  "%s: the notice stands still while it is read again, so nothing below it moves",
  async (_, path, part) => {
    sessionStorage.setItem("hz.token", "test-token");
    let again = () => {};
    let asked = 0;
    mockApi({
      [path]: async () => {
        asked += 1;
        if (asked > 1) await new Promise<void>((done) => (again = done));
        return { status: 404, body: { error: "not now" } };
      },
    });
    const client = queryClient();
    render(<Providers client={client}>{part}</Providers>);
    const notice = await screen.findByRole("alert");
    act(() => void client.invalidateQueries());
    await waitFor(() => expect(asked).toBe(2));
    await act(async () => {});
    expect(notice).toBeInTheDocument();
    await act(async () => again());
    await waitFor(() => expect(client.isFetching()).toBe(0));
    expect(notice).toBeInTheDocument();
  },
);
