// Older records at the foot of the Heinzel's page: the panels the chat's old Details block held (board 12, rejected),
// behind one closed fold, and only those that hold something. A review link (`?notification-chat=` and the like) lands on
// this page with the fold open; a review that is decided in the chat (`?agent-chat=`) opens the chat beside it.
import { useEffect, useState, useSyncExternalStore } from "react";
import { useSearchParams } from "react-router";
import type { SchemaChatSession } from "@/api/client";
import { useSetting } from "@/api/queries";
import type { components } from "@/api/schema";
import { authorityEpoch, subscribeAuthority } from "@/api/token";
import { AgentProposal } from "@/chat/AgentProposal";
import { AgentProposalSummary } from "@/chat/AgentProposalSummary";
import { AgentSchedules } from "@/chat/AgentSchedules";
import { ConnectedReadReview } from "@/chat/ConnectedReadReview";
import { ConnectedReadSetReview } from "@/chat/ConnectedReadSetReview";
import { ContractHistory } from "@/chat/ContractHistory";
import { NotificationPanel } from "@/chat/NotificationPanel";
import { ReleaseDraftActivity } from "@/chat/ReleaseDraftActivity";
import { SkillDraftPanel } from "@/chat/SkillDraftPanel";
import { t } from "@/i18n";
import { OPEN_CHAT, requestComposerFocus } from "@/lib/chatIntent";
import { PersonalArtifactLinks } from "@/pages/PersonalArtifacts";

import { type RecordEntry, useRecords } from "./records";

type Snapshot = components["schemas"]["SessionSnapshot"];

const ENTRIES = ["terms", "files", "notices", "sources", "skills", "turns", "releases"] as const;
/** The review links that end here, and the entry each one is about. */
const LINKS: readonly [string, RecordEntry][] = [
  ["contract-chat", "terms"],
  ["notification-chat", "notices"],
  ["connected-chat", "sources"],
  ["schedule-chat", "turns"],
];

export function ReviewsSection({ snapshot, busy }: { snapshot: Snapshot; busy: boolean }) {
  // A retired Heinzel never wakes: its page keeps the records and offers no decision.
  if (snapshot.state === "retired") return <Records snapshot={snapshot} />;
  return <Reviews snapshot={snapshot} busy={busy} />;
}

function Records({ snapshot }: { snapshot: Snapshot }) {
  const files = useRecords(snapshot.session_id, ["files"]).length > 0;
  return (
    <section aria-label={t("page.records")} className="flex flex-col gap-3">
      <h2 className="text-base font-semibold">{t("page.records")}</h2>
      <p className="text-sm text-muted-foreground">{t("page.retiredRecords")}</p>
      {files && (
        <PersonalArtifactLinks key={`artifacts:${snapshot.session_id}`} sessionId={snapshot.session_id} compact />
      )}
      <ContractHistory contracts={snapshot.contracts ?? []} />
    </section>
  );
}

function Reviews({ snapshot, busy }: { snapshot: Snapshot; busy: boolean }) {
  const team = useSetting("team", "name");
  const sessionId = snapshot.session_id;
  const authority = useSyncExternalStore(subscribeAuthority, authorityEpoch);
  const [params, setParams] = useSearchParams();
  const linked = LINKS.filter(([link]) => params.has(link)).map(([, entry]) => entry);
  const held = useRecords(sessionId, ENTRIES);
  const shows = (entry: RecordEntry) => held.includes(entry) || linked.includes(entry);
  const toReview = linked.length > 0;
  const [open, setOpen] = useState(toReview);
  // Its entries are read when the fold opens first, and then stay: closing it loses nothing half done.
  const [opened, setOpened] = useState(toReview);
  useEffect(() => {
    if (toReview) setOpen(true);
  }, [toReview]);
  if (open && !opened) setOpened(true);
  const [showProposal, setShowProposal] = useState(false);
  // The chat opens beside the page with this Heinzel (on a phone its tab), holding the review or the composer.
  const openChat = (review?: SchemaChatSession) => {
    setParams((current) => {
      const next = new URLSearchParams(current);
      next.set("chat", sessionId);
      if (review) next.set("agent-chat", review.id);
      return next;
    });
    window.dispatchEvent(new Event(OPEN_CHAT));
  };
  // Asking about sources is said in the chat: it opens, and the cursor waits in its composer.
  const ask = () => {
    openChat();
    requestComposerFocus();
  };
  const terms = (
    <details
      className="rounded-lg border border-border p-3"
      onToggle={(event) => {
        if (event.currentTarget.open) setShowProposal(true);
      }}
    >
      <summary className="cursor-pointer text-sm font-medium">{t("page.reviews.terms")}</summary>
      {showProposal && <AgentProposal sessionId={sessionId} />}
    </details>
  );
  const sourceReview = (
    <>
      <ConnectedReadReview key={`connected:${sessionId}`} sessionId={sessionId} conversationBusy={busy} />
      <ConnectedReadSetReview key={`connected-set:${sessionId}`} sessionId={sessionId} onAsk={ask} />
    </>
  );
  const contracts = snapshot.contracts ?? [];
  if (!ENTRIES.some(shows) && contracts.length === 0) return null;
  return (
    <section aria-label={t("page.reviews")}>
      <details open={open} onToggle={(event) => setOpen(event.currentTarget.open)}>
        <summary className="cursor-pointer py-1">
          <h2 className="inline text-base font-semibold">{t("page.reviews")}</h2>
        </summary>
        {opened && (
          <div className="flex flex-col gap-3 pt-3">
            {shows("terms") && terms}
            {shows("files") && <PersonalArtifactLinks key={`artifacts:${sessionId}`} sessionId={sessionId} compact />}
            {shows("terms") && <AgentProposalSummary sessionId={sessionId} />}
            {shows("notices") && <NotificationPanel key={`notification:${sessionId}`} sessionId={sessionId} />}
            {shows("sources") && sourceReview}
            <ContractHistory contracts={contracts} />
            {shows("skills") && <SkillDraftPanel key={`skills:${sessionId}`} sessionId={sessionId} team={team} />}
            {shows("turns") && <AgentSchedules key={sessionId} sessionId={sessionId} />}
            {shows("releases") && (
              <ReleaseDraftActivity
                key={`release-draft-${sessionId}`}
                authority={authority}
                sessionId={sessionId}
                conversationBusy={busy}
                onReview={openChat}
              />
            )}
          </div>
        )}
      </details>
    </section>
  );
}
