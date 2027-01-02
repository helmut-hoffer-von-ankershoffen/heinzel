// The contract graph on three made-up Macs. Used by the route sweep and the focused viewport proof.
import assert from "node:assert/strict";
export const crewAt = "2026-03-04T08:30:00Z";
const id = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";
const other = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAW";
const later = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAX";
const remote = `ws-${"a".repeat(32)}`;
const away = `ws-${"b".repeat(32)}`;
const look = { age: "grown", build: "regular", accessories: [], beard: "short", hat: "red" };
const connection = (id, name, there) => ({
  id,
  name,
  state: "joined",
  shares: "everything",
  there,
  heard: crewAt,
  chats: "open",
});
const neighbour = (id, name, link) => ({
  id,
  name,
  workspace: link.name,
  connection: link.id,
  there: link.there,
  heard: crewAt,
  as_of: crewAt,
  chats: link.there,
  look,
  jobs: [{ title: "Sort receipts", runs: "Fridays" }],
  wakes: [],
  page: "",
  home: "https://fixture.invalid",
  path: "/",
  tags: [],
  follows: [],
  role: "",
  mood: "",
  because: "",
});
const links = [connection(remote, "Workshop", true), connection(away, "Travel Mac", false)];
const evidence = (session_id, title, path) => ({
  session_id,
  more: false,
  widgets: [
    {
      id: "art-00000001",
      title: session_id === id ? "Notebook highlights" : "Readings this week",
      status: "placed",
      on_today: true,
      on_top: session_id !== id,
      updated_at: crewAt,
      job_ids: ["job-1"],
    },
  ],
  jobs: [
    {
      id: "job-1",
      title,
      runs: "Weekdays at 09:00",
      paused: false,
      last_run: crewAt,
      outcome: "done",
      watches: ["Files/notes.md"],
      watch_ids: ["watch-notes"],
    },
  ],
  changes: [{ id: "file-1", path, what: "changed", at: crewAt, connected: false, uncertain: false }],
});
export const crewAnswers = {
  "/api/heinzel/crew-net": {
    heinzels: [],
    topics: [{ topic: "readings", messages: 2 }],
    lines: [
      {
        one: { name: "Pip", workspace: "", workspace_name: "", heinzel: id },
        other: null,
        topic: "readings",
        follows: false,
        messages: 2,
        last: crewAt,
      },
    ],
    left_out: 0,
    missing: [],
  },
  "/api/heinzel/workflow": evidence(id, "Review the notebook", "Files/summary.md"),
  [`/api/there/${remote}/${other}/heinzel/workflow`]: evidence(other, "Collect readings", "Files/readings.md"),
  "/api/heinzel/graph": { nodes: [], edges: [], cycles: [], unmaintained: [], mermaid: "", next: [] },
  "/api/heinzel/list": { directories: [], heinzelmaennchen: [], filtered: false, next: [] },
  "/api/heinzel/playbooks": { playbooks: [], next: [] },
  "/api/system/capability/list": { adapters: [], uses: [], capabilities: [] },
  "/api/heinzel/workspaces": { name: "Studio", connections: links },
  "/api/heinzel/sessions": {
    sessions: [
      {
        session_id: id,
        name: "Pip",
        appearance: look,
        state: "awake",
        updated_at: crewAt,
        activity: "idle",
        last_seq: 2,
      },
    ],
  },
  "/api/heinzel/neighbours": { heinzels: [neighbour(other, "Fern", links[0]), neighbour(later, "Cedar", links[1])] },
};
// Override just the personal graph reads in the existing route sweep. Its legacy contract fixture stays in place.
export async function installCrew(page) {
  const handler = async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (
      path in crewAnswers &&
      (["/api/heinzel/workspaces", "/api/heinzel/sessions", "/api/heinzel/neighbours"].includes(path) ||
        path.endsWith("/workflow") ||
        path === "/api/heinzel/crew-net")
    ) {
      return route.fulfill({ json: crewAnswers[path] });
    }
    return route.fallback();
  };
  await page.route("**/api/**", handler);
  return () => page.unroute("**/api/**", handler);
}
export async function showCrew(page) {
  const section = page.getByRole("region", { name: "Your Macs at work" });
  const macs = section.getByRole("group", { name: "Show workspaces" });
  await macs.getByRole("radio", { name: "All Macs", exact: true }).waitFor();
  assert.equal(await macs.getByRole("radio", { name: "All Macs", exact: true }).isChecked(), true);
  for (const mac of ["Studio", "Workshop", "Travel Mac"])
    assert.equal(await section.getByRole("region", { name: mac, exact: true }).count(), 1);
  const local = section.getByRole("region", { name: "Studio" });
  await local.getByText("Review the notebook", { exact: true }).waitFor();
  await local.getByText(/Watches Files\/notes.md/).waitFor();
  await local.getByText("Files/summary.md", { exact: true }).waitFor();
  await local.getByRole("link", { name: "Notebook highlights" }).waitFor();
  const job = local.locator("summary").filter({ hasText: "Review the notebook" });
  await job.click();
  assert.equal(await local.getByText(/Watches Files\/notes.md/).isVisible(), false);
  await job.click();
  await local.getByText(/Watches Files\/notes.md/).waitFor();
  const remoteMac = section.getByRole("region", { name: "Workshop" });
  await remoteMac.getByRole("link", { name: "Readings this week" }).waitFor();
  await remoteMac.getByText("Collect readings", { exact: true }).waitFor();
  await section.getByRole("region", { name: "Travel Mac" }).getByText("Sort receipts", { exact: true }).waitFor();
  const filter = macs.getByRole("radio", { name: "Workshop", exact: true });
  const rect = await filter.boundingBox();
  assert.ok(rect && rect.height >= 44 && rect.width >= 44, `Workspace filter target: ${JSON.stringify(rect)}`);
  await filter.click();
  assert.equal(await section.getByRole("region", { name: "Studio" }).count(), 0);
  const person = remoteMac.getByRole("button", { name: /Fern/ });
  await person.click();
  assert.equal(await person.getAttribute("aria-expanded"), "false");
  await person.click();
  await remoteMac.getByText("Collect readings", { exact: true }).waitFor();
  await macs.getByRole("radio", { name: "All Macs", exact: true }).click();
  await local.getByText("Files/summary.md", { exact: true }).waitFor();
  await local.getByRole("link", { name: "Notebook highlights" }).click();
  await page.getByRole("heading", { name: "Notebook highlights" }).waitFor();
  await page.getByRole("link", { name: "Show on Today" }).waitFor();
  await page.getByRole("link", { name: "Back to workflow" }).click();
  const communication = page.getByRole("button", { name: /^Communication/ });
  await communication.click();
  await page.getByRole("radio", { name: "Topics", exact: true }).click();
  const connection = page
    .locator("#workflow-communication")
    .getByRole("radio", { name: /#readings/ })
    .first();
  await connection.check();
  assert.ok(await connection.isChecked());
  await page.getByRole("button", { name: "All connections", exact: true }).click();
  assert.equal(await connection.isChecked(), false);
  await page.getByRole("radio", { name: "All connections", exact: true }).click();
  await communication.click();
}
