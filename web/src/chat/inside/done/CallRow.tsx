// One call of a tool: opened it shows what went in and what came back, and for a sub-Heinzel each call it made.
import { Ban, Check, CircleDashed, Equal, Hourglass, Loader2, type LucideIcon, X } from "lucide-react";
import { useState } from "react";
import type { SchemaDoneCall, SchemaDoneCallOpened } from "@/api/schema";
import { t } from "@/i18n";
import { NotYet, Row } from "../Block";
import { Kept, Quiet, Under } from "./Pieces";
import { useCall } from "./read";
import { facts, lasted, when } from "./words";

const SIGNS: Record<SchemaDoneCall["status"], LucideIcon> = {
  completed: Check,
  failed: X,
  denied: Ban,
  unchanged: Equal,
  impossible: X,
  proposed: Hourglass,
  running: Loader2,
  dropped: CircleDashed,
};

/** The first line of what a sub-Heinzel's answer comes in; the heading says it. */
const FOUND = /^What your (?:helper|sub-Heinzel) found:\n/;

function Words({ opened, helper }: Readonly<{ opened: SchemaDoneCallOpened; helper: boolean }>) {
  if (opened.copy_kept !== "yes") return <Quiet>{t(`done.calls.${opened.copy_kept}`)}</Quiet>;
  const went = opened.went_in ?? [];
  const [only] = went;
  return (
    <>
      <Kept title={t("done.calls.wentIn")}>
        {went.length === 1 && only
          ? only.value
          : went.map(({ name, value }) => `${name}: ${value}`).join("\n") || t("done.calls.nothingIn")}
      </Kept>
      {opened.came_back ? (
        <Kept title={t(helper ? "done.calls.found" : "done.calls.cameBack")} mono={!helper}>
          {helper ? opened.came_back.replace(FOUND, "") : opened.came_back}
        </Kept>
      ) : (
        <Quiet>{t("done.calls.nothingBack")}</Quiet>
      )}
      {opened.whole === false && <Quiet>{t("done.cut")}</Quiet>}
      {opened.hidden && <Quiet>{t("done.hidden")}</Quiet>}
    </>
  );
}

function Opened({ sessionId, call }: Readonly<{ sessionId: string; call: SchemaDoneCall }>) {
  const read = useCall(sessionId, call.id);
  const inner = call.calls ?? [];
  return (
    <Under>
      {read.data ? (
        <Words opened={read.data} helper={call.tool === "hz:helper"} />
      ) : (
        <NotYet read={read} failed={t("done.unread")} />
      )}
      {inner.length > 0 && (
        <div className="flex min-w-0 flex-col gap-1">
          <p className="text-xs font-medium text-muted-foreground">{t("done.calls.itsCalls")}</p>
          <CallList sessionId={sessionId} calls={inner} />
        </div>
      )}
    </Under>
  );
}

function CallRow({ sessionId, call }: Readonly<{ sessionId: string; call: SchemaDoneCall }>) {
  const [open, setOpen] = useState(false);
  const failed = call.commands_failed ?? 0;
  return (
    <li className="flex flex-col">
      <Row
        icon={SIGNS[call.status]}
        title={call.about ? `${call.title}: ${call.about}` : call.title}
        note={facts(
          t(`done.calls.${call.status}`),
          failed > 0 && t(failed === 1 ? "done.calls.oneFailed" : "done.calls.someFailed", { count: failed }),
          when(call.at),
          call.seconds != null && lasted(call.seconds),
        )}
        expanded={open}
        onClick={() => setOpen(!open)}
      />
      {open && <Opened sessionId={sessionId} call={call} />}
    </li>
  );
}

export function CallList({ sessionId, calls }: Readonly<{ sessionId: string; calls: SchemaDoneCall[] }>) {
  return (
    <ul className="flex flex-col">
      {calls.map((call) => (
        <CallRow key={call.id} sessionId={sessionId} call={call} />
      ))}
    </ul>
  );
}
