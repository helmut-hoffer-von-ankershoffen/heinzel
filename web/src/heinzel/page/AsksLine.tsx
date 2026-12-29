// Something waits for the person's answer: its card stands in the chat, once, and here is the way to it.
import { MessageCircleQuestion } from "lucide-react";
import { Button } from "@/components/ui/button";
import type { HeinzelJobs } from "@/heinzel/jobs/types";
import { t } from "@/i18n";
import { useOpenChat } from "@/lib/chatIntent";

export function AsksLine({
  sessionId,
  name,
  jobs,
}: {
  sessionId: string;
  name: string;
  jobs: HeinzelJobs | undefined;
}) {
  const openChat = useOpenChat();
  const open = (jobs?.asks ?? []).filter(({ state }) => state === "open").length;
  if (open === 0) return null;
  return (
    <div className="flex flex-wrap items-center gap-3 rounded-xl border border-border bg-card p-3 text-sm @lg:text-base">
      <p role="status" className="min-w-0 flex-1 font-medium">
        {open === 1 ? t("page.asks.one", { name }) : t("page.asks.more", { name, count: open })}
      </p>
      <Button type="button" className="min-h-11" onClick={() => openChat(sessionId)}>
        <MessageCircleQuestion aria-hidden />
        {t("page.asks.answer")}
      </Button>
    </div>
  );
}
