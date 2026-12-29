// What the tab says of a topic that a Heinzel follows: whether it hears of it, or hz alerts its person.
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { expect, it, vi } from "vitest";
import { Providers, queryClient } from "@/app/providers";
import Crew from "./Crew";
import type { TopicsOf } from "./net";

const follows: TopicsOf["follows"] = [
  { topic: "hedge", since: null, at_once: false, alert: true, last: null },
  { topic: "garden", since: null, at_once: true, alert: false, last: null },
  { topic: "choir", since: null, at_once: false, alert: false, last: null },
];
vi.mock("./Talks", () => ({ Talks: () => null }));
vi.mock("./net", async (original) => ({
  ...(await original<object>()),
  useTopicsOf: () => ({ data: { follows, writes: [] }, missing: false }),
}));

it("says that you are alerted at once where it follows for you alone", () => {
  render(
    <Providers client={queryClient()}>
      <MemoryRouter>
        <Crew
          sessionId="hz-01ARZ3NDEKTSV4RRFFQ69G5FAV"
          name="Helmi"
          size="page"
          newest="m1"
          retired={false}
          leave={(go) => go}
          toAll={null}
        />
      </MemoryRouter>
    </Providers>,
  );
  const rows = screen.getAllByRole("listitem").map((row) => row.textContent);
  expect(rows[0]).toContain("alerts you at once");
  expect(rows[0]).not.toContain("hears it");
  expect(rows[1]).toContain("hears it at once");
  expect(rows[2]).toContain("hears it collected");
});
