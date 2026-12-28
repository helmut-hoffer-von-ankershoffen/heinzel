// A name and a look the Heinzel suggested in the chat, on its page: as the picture it would be, and one press to take it.
import { useQuery } from "@tanstack/react-query";
import { Check } from "lucide-react";
import { api, problem } from "@/api/client";
import { keys } from "@/api/keys";
import type { components } from "@/api/schema";
import { HeinzelAvatar } from "@/components/HeinzelAvatar";
import { Button } from "@/components/ui/button";
import { appearanceLook } from "@/heinzel/look";
import { t } from "@/i18n";
import { type Profile, profileOf, sameProfile } from "./useProfile";

export function SuggestedLook({
  snapshot,
  onUse,
}: {
  snapshot: components["schemas"]["SessionSnapshot"];
  onUse: (profile: Profile) => void;
}) {
  const { session_id: sessionId, profile_revision: revision } = snapshot;
  const { data: offer } = useQuery({
    queryKey: keys.heinzel.profileProposal(sessionId),
    queryFn: async () => {
      const { data, error, response } = await api.GET("/heinzel/latest-profile-proposal", {
        params: { query: { session_id: sessionId } },
      });
      if (!response.ok || data === undefined) throw problem(response.status, error);
      if (data && (data.session_id !== sessionId || data.status !== "proposed")) return null;
      return data;
    },
    retry: false,
  });
  if (!offer || offer.expected_revision !== revision) return null;
  const { name, appearance } = offer;
  if (sameProfile({ name, appearance }, profileOf(snapshot))) return null;
  return (
    <div className="flex flex-wrap items-center gap-3 rounded-xl border border-border bg-card p-3 text-sm">
      <HeinzelAvatar {...appearanceLook(appearance)} className="h-16 w-auto shrink-0" />
      <p className="min-w-0 flex-1 [overflow-wrap:anywhere]">{t("page.suggested", { was: snapshot.name, name })}</p>
      <Button type="button" className="min-h-11" onClick={() => onUse({ name, appearance })}>
        <Check aria-hidden />
        {t("page.useSuggestion")}
      </Button>
    </div>
  );
}
