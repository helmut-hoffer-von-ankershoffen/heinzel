// What `/api/heinzel/data-rights` answers in tests: nothing asked, allowed or missed, unless a test says so.
import type { SchemaDataRights } from "@/api/client";

export const dataRights = (session: string, more: Partial<SchemaDataRights> = {}) => ({
  "/api/heinzel/data-rights": () => ({
    session_id: session,
    ai: "Claude Code",
    allowed: [],
    questions: [],
    missed: [],
    kept_in: null,
    ...more,
  }),
});
