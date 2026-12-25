// Who pays for a job's thinking: the AI access this Heinzel uses, as hz knows it now. It is no part of what the yes
// covers, for a person may choose another access later; when hz can't tell, there is no line.
import { useQuery } from "@tanstack/react-query";
import { api, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import { useAiAccess, useHeinzelLevel } from "@/api/queries";
import { t } from "@/i18n";

/** `fresh`: another Heinzel that is only suggested; it starts with the AI access in use. */
export function useWhoPays(sessionId: string, fresh = false): string | null {
  const level = useHeinzelLevel(sessionId).data;
  const options = useAiAccess().data?.options;
  const used = useQuery({ queryKey: keys.ai.models, queryFn: () => unwrap(api.GET("/ai/models")), retry: false }).data;
  const own = fresh ? null : level?.provider;
  if (own === undefined || !used?.access) return null;
  if (own && own !== used.access) {
    const title = options?.find((option) => option.name === own)?.title;
    return title ? t("jobs.pays.other", { title }) : null;
  }
  return t(used.billing ? `jobs.pays.${used.billing}` : "jobs.pays.other", { title: used.title });
}
