// The meeting answers the server's tests pin (tests/fixtures/meetings/*.json), shared by Python, web and Swift tests:
// each file holds the countdown/agenda inputs and the `expected` answer of `GET /api/org/meetings`.
import type { SchemaMeetingCards } from "@/api/client";

type Fixture = { expected: SchemaMeetingCards };
const files = import.meta.glob<Fixture>("../../../tests/fixtures/meetings/*.json", { eager: true, import: "default" });

export const FIXTURES: Record<string, SchemaMeetingCards> = Object.fromEntries(
  Object.entries(files).map(([path, value]) => [path.replace(/^.*\/(.*)\.json$/, "$1"), value.expected]),
);
export const NAMES = Object.keys(FIXTURES).sort((a, b) => a.localeCompare(b));
