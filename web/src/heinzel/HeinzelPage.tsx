// The address of a Heinzel (`/heinzel/:id`): "Inside NAME", large in the page's place (ADR 0242). The view itself is
// the one that also stands small beside the chat (`chat/inside/InsideHost.tsx`); this page is the place it is put in,
// or says that nobody here has that address.
import { useQuery } from "@tanstack/react-query";
import { useParams } from "react-router";
import { keys } from "@/api/keys";
import { useThere } from "@/api/there";
import { useSlotRef } from "@/chat/inside/slots";
import { readSession, sharedSession } from "@/chat/sessionQuery";
import { t } from "@/i18n";
import { isDurableSession } from "@/lib/chatIntent";
import { NotHere } from "./page/NotHere";

export function HeinzelPage() {
  const { id = "" } = useParams();
  const valid = isDurableSession(id);
  /** Its page is where it lives; from here one has its chat (ADR 0243). */
  const there = useThere(id) !== undefined;
  // The chat's own key for its first page: a save here shows in the chat's head at once, and the other way round.
  const read = useQuery({
    queryKey: keys.heinzel.session(id),
    queryFn: () => readSession(id),
    structuralSharing: sharedSession,
    enabled: valid && !there,
    retry: false,
  });
  const place = useSlotRef("page", id);
  if (there || !valid) return <NotHere sessionId={id} />;
  if (read.data?.session_id === id) return <div ref={place} className="contents" />;
  if (read.isError) return <NotHere sessionId={id} />;
  return (
    <div className="mx-auto max-w-3xl p-6">
      <p role="status">{t("state.loading")}</p>
    </div>
  );
}
