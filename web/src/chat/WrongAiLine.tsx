// Above the composer, before anybody types, and above its jobs, which wait: this hz uses an AI that Heinzels can't work
// through or that nobody signed in to, or the Heinzel has cost what it may. Said here once, in one sentence, and the first
// press does what the sentence asks for; another AI that is ready comes second. Nothing is switched without the press.
import { useQueryClient } from "@tanstack/react-query";
import { Settings } from "lucide-react";
import { useEffect } from "react";
import { keys } from "@/api/keys";
import { useHeinzelLevel, useSetAiAccess, useSetHeinzelLevel } from "@/api/queries";
import { PaneAction, PaneActions } from "@/components/PaneActions";
import { Button } from "@/components/ui/button";
import { limitSetting, type WrongAi } from "@/heinzel/wrongAi";
import { t } from "@/i18n";

/** What is wrong, about the Heinzel called `name`. */
function sentence({ says, limit, title, lacks }: WrongAi, name: string): string {
  if (limit) return says;
  if (!title) return t("wrongAi.none", { name });
  if (lacks) return t(lacks === "key" ? "wrongAi.needsKey" : "wrongAi.needsSignIn", { name, ai: title });
  return t("wrongAi.cannot", { name, ai: title });
}

/** The words of the way to where it is mended. */
function wayTo({ limit, own, title, lacks }: WrongAi): string {
  if (limit) return t("chat.limit.change");
  if (title && lacks) return t(lacks === "key" ? "wrongAi.addKey" : "wrongAi.signIn");
  return t(own ? "wrongAi.choose" : "wrongAi.settings");
}

const AGAIN_MS = 15_000;
/** It may be mended elsewhere, in a browser or another window: asked again while this stands here, and never else. */
function useAskAgain(on: boolean) {
  const client = useQueryClient();
  useEffect(() => {
    if (!on) return;
    const ask = () => {
      if (document.visibilityState !== "visible") return;
      void client.invalidateQueries({ queryKey: keys.heinzel.levels });
      void client.invalidateQueries({ queryKey: keys.ai.access.list });
    };
    const timer = window.setInterval(ask, AGAIN_MS);
    window.addEventListener("focus", ask);
    return () => {
      window.clearInterval(timer);
      window.removeEventListener("focus", ask);
    };
  }, [on, client]);
}

/** One press, and this Heinzel, or every one that has no AI of its own, answers with the AI that is ready. */
function UseReady({ sessionId, wrong, first }: { sessionId: string; wrong: WrongAi; first: boolean }) {
  const level = useHeinzelLevel(sessionId).data;
  const all = useSetAiAccess();
  const mine = useSetHeinzelLevel(sessionId);
  const { ready } = wrong;
  if (!ready || !level) return null;
  const own = level.provider !== null;
  const change = own ? mine : all;
  return (
    <>
      <Button
        type="button"
        variant={first ? "solid" : "outline"}
        className="min-h-11"
        disabled={change.isPending}
        onClick={() => {
          if (own) mine.mutate({ provider: ready.name, expectedRevision: level.profile_revision });
          else all.mutate(ready.name);
        }}
      >
        {t("wrongAi.use", { ai: ready.title })}
      </Button>
      {change.isError && <p role="alert">{t("wrongAi.useFailed")}</p>}
    </>
  );
}

export function WrongAiLine({
  wrong,
  settings,
  page = null,
  name,
  sessionId,
  onOwn,
}: {
  wrong: WrongAi;
  settings: string;
  /** Where the Heinzel's own AI is chosen, as an address; inside the Heinzel itself `onOwn` leads there. */
  page?: string | null;
  /** In its chat: who can't answer, and whose AI one press changes. */
  name?: string;
  sessionId?: string;
  /** Inside the Heinzel: opens the line where its own AI is chosen. */
  onOwn?: () => void;
}) {
  const to = wrong.limit ? limitSetting(wrong.limit) : wrong.own ? page : settings;
  const other = sessionId && wrong.ready && !wrong.limit ? sessionId : null;
  // What the sentence asks for comes first; where the AI can't do it at all, the one that can is the only answer.
  const mend = to && !(other && !wrong.lacks) ? to : null;
  useAskAgain(Boolean(name));
  return (
    <div data-wrong-ai="" className="flex flex-col gap-2 rounded-lg border border-warn bg-card p-3 text-sm">
      <p role="status">{name ? sentence(wrong, name) : wrong.says}</p>
      {name && wrong.command && (
        <p className="text-muted-foreground">
          {t("wrongAi.command")} <code className="break-words text-foreground">{wrong.command}</code>
        </p>
      )}
      {name ? (
        <div className="flex flex-wrap items-center gap-2">
          {mend && (
            <PaneActions words="all" className="mt-0 border-t-0 p-0">
              <PaneAction primary icon={Settings} to={mend} className="min-h-11 px-3 text-sm">
                {wayTo(wrong)}
              </PaneAction>
            </PaneActions>
          )}
          {other && <UseReady sessionId={other} wrong={wrong} first={!mend} />}
        </div>
      ) : (
        to && (
          <PaneActions className="mt-0 border-t-0 p-0">
            <PaneAction icon={Settings} to={to}>
              {t(wrong.limit ? "chat.limit.change" : wrong.own ? "wrongAi.choose" : "wrongAi.settings")}
            </PaneAction>
          </PaneActions>
        )
      )}
      {!name && !to && wrong.own && onOwn && (
        <PaneActions className="mt-0 border-t-0 p-0">
          <PaneAction icon={Settings} onClick={onOwn}>
            {t("wrongAi.choose")}
          </PaneAction>
        </PaneActions>
      )}
    </div>
  );
}
