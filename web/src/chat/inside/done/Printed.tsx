// What a command or a sub-Heinzel was told and what came of it, read as it grows.

import type { SchemaDoneCommand } from "@/api/schema";
import { Reading } from "@/chat/steps/Reading";
import { useSay } from "@/chat/steps/talk";
import { commandWords } from "@/chat/steps/words";
import { t } from "@/i18n";
import { Kept, Older, Quiet } from "./Pieces";
import { useWork } from "./read";

export function Printed({ read, helper = false }: Readonly<{ read: ReturnType<typeof useWork>; helper?: boolean }>) {
  const say = useSay();
  const parts = (read.data?.pages ?? []).flatMap(({ opened }) => opened ?? []);
  const [last] = parts;
  if (!last) return null;
  const text = parts
    .map((part) => part.text)
    .reverse()
    .join("\n");
  return (
    <>
      {last.line && (
        <Kept title={helper ? t("done.work.task") : say("steps.line")} mono={!helper}>
          {last.line}
        </Kept>
      )}
      {last.outside && <Quiet>{say("steps.outside")}</Quiet>}
      <Older read={read} label={say("steps.earlier")} />
      {text ? (
        <Kept title={helper ? t("done.work.answer") : say("steps.printed")} mono={!helper}>
          {text}
        </Kept>
      ) : last.running ? (
        !helper && <Quiet>{say("steps.silentYet")}</Quiet>
      ) : (
        <Quiet>{helper ? t("done.work.noAnswer") : say("steps.silent")}</Quiet>
      )}
      {!last.whole && <Quiet>{t("done.cut")}</Quiet>}
      {parts.some(({ hidden }) => hidden) && <Quiet>{say("steps.hidden")}</Quiet>}
    </>
  );
}

/** One command of a call. `went`: with its name and how it stands, for the call started more than this one. */
export function Command({
  sessionId,
  id,
  went,
}: Readonly<{ sessionId: string; id: string; went?: SchemaDoneCommand | undefined }>) {
  const say = useSay();
  const read = useWork(sessionId, id);
  const last = read.data?.pages[0]?.opened;
  if (!last) return <Reading read={read} />;
  return (
    <div className="flex min-w-0 flex-col gap-3">
      {went && (
        <p className="text-xs [overflow-wrap:anywhere]">
          {last.name && <span className="font-medium">{last.name}</span>}
          <span className="text-muted-foreground">
            {last.name && " · "}
            {commandWords(say, went)}
          </span>
        </p>
      )}
      <Printed read={read} />
    </div>
  );
}
