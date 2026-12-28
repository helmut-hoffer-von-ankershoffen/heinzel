// What a chat asks hz about its Heinzel in tests: nothing asked, allowed or missed, and no job, unless a test says so.
import type { SchemaDataRights } from "@/api/client";
import { heinzelJobs } from "./jobs";

export const dataRights = (session: string, more: Partial<SchemaDataRights> = {}) => ({
  "/api/heinzel/data-rights": () => ({
    session_id: session,
    ai: "Claude Code",
    allowed: [],
    hours: [],
    questions: [],
    closed: [],
    missed: [],
    kept_in: null,
    ...more,
  }),
  "/api/heinzel/web-searches": () => ({ session_id: session, question: null, turns: [] }),
  "/api/heinzel/jobs": () => heinzelJobs({ session_id: session }),
});
