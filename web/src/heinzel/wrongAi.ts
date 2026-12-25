// Whether a Heinzel can answer with the AI that is chosen now (`hz heinzel level`, ADR 0158). hz runs Heinzels through
// Claude Code or a plugin's own models; with another choice every message would fail, so the chat says it beforehand.
import { useAiAccess, useHeinzelLevel } from "@/api/queries";
import { t } from "@/i18n";

const CLAUDE_CODE = "claude-code";

export type WrongAi = {
  /** Why it can't answer, in words. */
  says: string;
  /** Set on this Heinzel itself, so its own page changes it and not Settings. */
  own: boolean;
};

export function useWrongAi(sessionId: string): WrongAi | null {
  const level = useHeinzelLevel(sessionId).data;
  const access = useAiAccess().data;
  if (!level || !access || level.runs_as) return null;
  const chosen = level.provider ?? access.selected;
  const option = access.options.find((one) => one.name === chosen);
  // Claude Code itself, or a plugin's models, for another reason: the reason is hz's to say (`problem`).
  if (chosen === CLAUDE_CODE || option?.core_engine || option?.plugin) return null;
  const title = option?.title ?? chosen;
  const uses = !title ? t("wrongAi.none") : level.provider ? t("wrongAi.own", { title }) : t("wrongAi.uses", { title });
  return { says: `${t("wrongAi.works")} ${uses}`, own: level.provider !== null };
}
