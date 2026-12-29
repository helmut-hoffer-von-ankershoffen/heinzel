// The one question before a Heinzel is deleted for good (ADR 0148): what goes, what stays, that there is no way back,
// and the gentler way. The chat's own menu, the end of "Customize" and the foot of a retired one's chat open the same one.
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Archive, Trash2 } from "lucide-react";
import { type RefObject, useEffect, useId, useRef, useState } from "react";
import { api } from "@/api/client";
import { keys } from "@/api/keys";
import { dropUnsaved } from "@/chat/inside/unsaved";
import { result } from "@/chat/sessionQuery";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { dayHeading } from "@/lib/dayTime";
import { leaves } from "./news";
import { ConfirmDialog } from "./page/ConfirmDialog";

/** Drop what this browser keeps of a chat that is gone: every key that names it, and every one that points to it. */
export function forgetStored(sessionId: string) {
  for (const area of ["sessionStorage", "localStorage"] as const) {
    try {
      const storage = window[area];
      for (const key of Object.keys(storage))
        if (key.includes(sessionId) || storage.getItem(key) === sessionId) storage.removeItem(key);
    } catch {
      // Storage blocked: nothing was kept there.
    }
  }
}

const said = (failure: unknown) =>
  failure instanceof Error && failure.message && !failure.message.startsWith("HTTP ")
    ? failure.message
    : t("gone.failed");

type Unclear = { name: string; changed: string };

/** Damaged chats that may be another Heinzel's: each stays until its own press, and Doctor names it from then on. */
function UnclearChats({
  sessionId,
  name,
  found,
  onBusy,
}: Readonly<{ sessionId: string; name: string; found: Unclear[]; onBusy: (busy: boolean) => void }>) {
  const [chats, setChats] = useState(found);
  const [busy, setBusy] = useState(false);
  const [fault, setFault] = useState<string | null>(null);
  const words = useRef<HTMLParagraphElement>(null);
  const id = useId();
  const remove = async (chat: string) => {
    if (busy) return;
    setBusy(true);
    onBusy(true);
    setFault(null);
    try {
      const body = { session_id: sessionId, chat, may_be_of_another: true };
      setChats(await result(api.POST("/heinzel/delete-unclear-chat", { body })));
      words.current?.focus(); // the pressed button is gone
    } catch (failure) {
      setFault(said(failure));
    } finally {
      setBusy(false);
      onBusy(false);
    }
  };
  const one = chats.length === 1;
  return (
    <div className="flex flex-col gap-2">
      <p ref={words} tabIndex={-1} role="status" className="outline-none">
        {chats.length < found.length && `${t("gone.unclearGone")} `}
        {chats.length > 0 && t(one ? "gone.unclear" : "gone.unclears", { name, count: chats.length })}
      </p>
      {chats.map((chat) => (
        <div key={chat.name} className="flex flex-wrap items-center justify-between gap-2">
          <span id={`${id}-${chat.name}`} className="text-muted-foreground">
            {t("gone.unclearChanged", { day: dayHeading(chat.changed) })}
          </span>
          <Button
            type="button"
            variant="outline"
            className="min-h-11 text-bad"
            aria-describedby={`${id}-${chat.name} ${id}-risk`}
            disabled={busy}
            onClick={() => void remove(chat.name)}
          >
            <Trash2 aria-hidden />
            {t("gone.unclearDelete")}
          </Button>
        </div>
      ))}
      {chats.length > 0 && <p id={`${id}-risk`}>{t(one ? "gone.unclearRisk" : "gone.unclearsRisk")}</p>}
      {fault && (
        <p role="alert" className="text-bad">
          {fault}
        </p>
      )}
    </div>
  );
}

export function DeleteForGood({
  sessionId,
  name,
  retired,
  opener,
  onClose,
  onGone,
}: Readonly<{
  sessionId: string;
  name: string;
  /** Already put away: the gentler way is behind it. */
  retired: boolean;
  opener: RefObject<HTMLElement | null>;
  onClose: () => void;
  /** It is deleted, or put away: whoever shows this chat leaves it. */
  onGone: () => void;
}>) {
  const client = useQueryClient();
  const [busy, setBusy] = useState<"delete" | "retire" | null>(null);
  const [fault, setFault] = useState<string | null>(null);
  const [left, setLeft] = useState<{
    waits: string[];
    stays: string[];
    unknown: boolean;
    why: string;
    unclear: Unclear[];
  } | null>(null);
  const [more, setMore] = useState(false);
  const goes = useQuery({
    queryKey: keys.heinzel.deletionPreview(sessionId),
    queryFn: () => result(api.GET("/heinzel/deletion-preview", { params: { query: { session_id: sessionId } } })),
    enabled: left === null && busy === null,
    gcTime: 0,
    retry: false,
  });
  /** Its page behind this question stays while it is asked, and goes with it. */
  const ends = useRef<(() => void) | null>(null);
  useEffect(() => () => ends.current?.(), []);
  const leave = () => {
    void client.invalidateQueries({ queryKey: keys.heinzel.sessions });
    onGone();
    ends.current?.(); // the chat this question stands in waits for it before it makes room for another one
    ends.current = null;
  };
  const act = async (what: "delete" | "retire") => {
    if (busy) return;
    setBusy(what);
    setFault(null);
    try {
      if (what === "retire") {
        await result(api.POST("/heinzel/retire", { body: { session_id: sessionId, request_id: crypto.randomUUID() } }));
        leave();
        return;
      }
      ends.current ??= leaves(client, sessionId);
      const deleted = await result(
        api.POST("/heinzel/delete-for-good", { body: { session_id: sessionId, cannot_be_undone: true } }),
      );
      forgetStored(sessionId);
      dropUnsaved(sessionId);
      const {
        waits_for: waits = [],
        stays_on: stays = [],
        copies_unknown: unknown = false,
        unfinished: why = "",
        unclear_chats: unclear = [],
      } = deleted;
      if (waits.length + stays.length + unclear.length > 0 || unknown || why)
        setLeft({ waits, stays, unknown, why, unclear });
      else leave();
    } catch (failure) {
      setFault(said(failure));
    } finally {
      setBusy(null);
    }
  };
  if (left)
    return (
      <ConfirmDialog
        key="left" // a window of its own: the button that was pressed is gone, so the focus starts anew
        title={t("gone.waitsTitle", { name })}
        cancel={t("gone.close")}
        opener={opener}
        busy={more}
        onCancel={leave}
      >
        {left.why && <p>{t("gone.unfinished", { why: left.why.replace(/\.?$/, ".") })}</p>}
        {left.waits.length > 0 && <p>{t("gone.waits", { name, machines: left.waits.join(", ") })}</p>}
        {left.stays.length > 0 && <p>{t("gone.staysOn", { name, machines: left.stays.join(", ") })}</p>}
        {left.unknown && <p>{t("gone.unknown")}</p>}
        {left.unclear.length > 0 && (
          <UnclearChats sessionId={sessionId} name={name} found={left.unclear} onBusy={setMore} />
        )}
      </ConfirmDialog>
    );
  const { jobs = [], files = 0, lives_on: livesOn = "", came_from: cameFrom = "" } = goes.data ?? {};
  return (
    <ConfirmDialog
      title={t("gone.title", { name })}
      confirm={t("gone.confirm")}
      cancel={t("gone.keep", { name })}
      opener={opener}
      busy={busy !== null}
      ready={!goes.isPending}
      destructive
      onConfirm={() => void act("delete")}
      onCancel={onClose}
    >
      <p>
        {t("gone.what", { name })} {jobs.length > 0 && `${t("gone.jobs", { jobs: jobs.join(", ") })} `}
        {files > 0 && `${files === 1 ? t("gone.file") : t("gone.files", { count: files })} `}
        {!livesOn && t("gone.page", { name })}
        {goes.isError && ` ${t("gone.cantTell")}`}
      </p>
      {livesOn && <p>{t("gone.livesOn", { name, machine: livesOn })}</p>}
      {cameFrom && <p>{t("gone.cameFrom", { name, machine: cameFrom })}</p>}
      <p>{t("gone.stays", { name })}</p>
      <p className="font-medium">{t("gone.noWay")}</p>
      {!retired && (
        <div className="flex flex-col items-start gap-2 pt-3">
          <p className="text-muted-foreground">{t("gone.gentler", { name })}</p>
          <Button
            type="button"
            variant="outline"
            className="min-h-11"
            disabled={busy !== null}
            onClick={() => void act("retire")}
          >
            <Archive aria-hidden />
            {t("gone.retire")}
          </Button>
        </div>
      )}
      {busy === "delete" && <p role="status">{t("gone.working", { name })}</p>}
      {fault && (
        <p role="alert" className="text-bad">
          {fault}
        </p>
      )}
    </ConfirmDialog>
  );
}
