// The words of the texts a Heinzel wrote and its person decided about: how long hz keeps them, and one press that
// clears them now (ADR 0197). Nothing stands here while there are none. A part of "What it may use" on its page.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useId, useRef, useState } from "react";
import { api, type SchemaChatAction, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import { readActions, waits } from "@/chat/HeinzelActions";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { ConfirmDialog } from "./ConfirmDialog";

/** Whether a press could clear it: it has words, and no other press needs them any more. */
const kept = (action: SchemaChatAction) => action.letter?.text && !waits(action) && action.status !== "running";

export function KeptWords({ sessionId, name }: { readonly sessionId: string; readonly name: string }) {
  const heading = useId();
  const title = useRef<HTMLHeadingElement>(null);
  const back = useRef<HTMLElement>(null);
  const [asking, setAsking] = useState(false);
  const client = useQueryClient();
  const chats = useQuery(readActions(sessionId, "page"));
  const clear = useMutation({
    mutationFn: () =>
      unwrap(api.POST("/system/runner/chat/clear-words", { params: { query: { durable_session: sessionId } } })),
    onSettled: () => client.invalidateQueries({ queryKey: keys.system.runner.chat.ofHeinzel(sessionId) }),
  });
  const count = (chats.data ?? []).flatMap((chat) => (chat.actions ?? []).filter(kept)).length;
  if (count === 0 && !clear.isSuccess) return null;
  const close = (focus: HTMLElement | null) => {
    back.current = focus;
    setAsking(false);
  };
  return (
    <section aria-labelledby={heading} className="flex flex-col gap-2 text-sm">
      <h3 id={heading} ref={title} tabIndex={-1} className="font-medium outline-none">
        {t("words.title")}
      </h3>
      {count > 0 && (
        <>
          <p className="text-muted-foreground">
            {count === 1 ? t("words.keptOne", { name }) : t("words.kept", { name, count: String(count) })}
          </p>
          <Button
            type="button"
            data-pane-action
            className="self-start"
            onClick={(event) => {
              back.current = event.currentTarget;
              clear.reset();
              setAsking(true);
            }}
          >
            {t("words.clear")}
          </Button>
        </>
      )}
      {clear.isSuccess && <p role="status">{t("words.cleared")}</p>}
      {clear.isError && <p role="alert">{t("words.failed")}</p>}
      {asking && (
        <ConfirmDialog
          title={t("words.ask")}
          confirm={t("words.clear")}
          cancel={t("words.keep")}
          opener={back}
          busy={clear.isPending}
          destructive
          onCancel={() => close(back.current)}
          onConfirm={() => clear.mutate(undefined, { onSettled: () => close(title.current) })}
        >
          <p>{t("words.means")}</p>
        </ConfirmDialog>
      )}
    </section>
  );
}
