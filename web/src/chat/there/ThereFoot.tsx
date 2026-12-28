// Above the message field of a chat whose Heinzel lives on another computer (ADR 0243): that it isn't there now, and what
// the person wrote meanwhile. It waits in this hz and goes over once, by itself; until then it can be taken back.
import { useQueryClient } from "@tanstack/react-query";
import { CloudOff, X } from "lucide-react";
import { useEffect, useRef } from "react";
import { keys } from "@/api/keys";
import { useThere } from "@/api/there";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { useDropKept, useKept, useNeighbours } from "@/workspaces/workspaces";

/** Whether the other computer answers now; nothing for a Heinzel that lives here. */
export function useThereNow(sessionId: string): { name: string; there: boolean } | null {
  const lives = useThere(sessionId);
  const one = useNeighbours(lives !== undefined).data?.find(({ id }) => id === sessionId);
  return lives ? { name: lives.workspace, there: one?.there ?? true } : null;
}

export function ThereFoot({ sessionId, name }: Readonly<{ sessionId: string; name: string }>) {
  const client = useQueryClient();
  const now = useThereNow(sessionId);
  const connection = useThere(sessionId)?.connection ?? "";
  const kept = useKept(connection, sessionId).data ?? [];
  const drop = useDropKept(connection, sessionId);
  // One that went over stands in the conversation from now on.
  const before = useRef(kept.length);
  useEffect(() => {
    if (kept.length < before.current) void client.invalidateQueries({ queryKey: keys.heinzel.session(sessionId) });
    before.current = kept.length;
  }, [client, kept.length, sessionId]);
  if (!now || (now.there && kept.length === 0)) return null;
  return (
    <section
      aria-label={t("there.title", { name: now.name })}
      className="flex min-h-0 flex-col gap-2 overflow-y-auto border-b border-border p-3 text-sm"
    >
      {!now.there && (
        <p role="status" className="flex items-start gap-2">
          <CloudOff aria-hidden className="mt-0.5 size-4 shrink-0" />
          {t("there.away", { place: now.name, name })}
        </p>
      )}
      {kept.length > 0 && (
        <ul className="flex flex-col gap-1">
          {kept.map((each) => (
            <li key={each.request_id} className="flex min-w-0 items-start gap-2 rounded-lg bg-muted py-1 pr-1 pl-3">
              <span className="min-w-0 flex-1 py-1.5">
                <span className="line-clamp-3 whitespace-pre-wrap [overflow-wrap:anywhere]">{each.text}</span>
                <span className="block text-xs text-muted-foreground [overflow-wrap:anywhere]">
                  {each.why ? t("there.notGone", { why: each.why }) : t("there.waits", { place: now.name })}
                </span>
              </span>
              <Button
                type="button"
                variant="ghost"
                size="icon"
                className="size-11 shrink-0"
                aria-label={t("there.takeBack")}
                title={t("there.takeBack")}
                disabled={drop.isPending}
                onClick={() => drop.mutate(each.request_id)}
              >
                <X aria-hidden />
              </Button>
            </li>
          ))}
        </ul>
      )}
      {drop.error && <p role="alert">{drop.error.message}</p>}
    </section>
  );
}
