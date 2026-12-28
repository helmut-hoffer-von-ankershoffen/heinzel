// "What it senses", one closed line until somebody wants all of it: exactly what hz tells a Heinzel of its
// surroundings, from the function that tells it (ADR 0229), as it is now, and what it last heard where that differs. The
// lines themselves stand below, word for word, for they go to the company whose AI answers.
import { useQuery } from "@tanstack/react-query";
import { Eye } from "lucide-react";
import { useId, useState } from "react";
import { api, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import { MoreLine } from "@/components/ui/nav-row";
import { t } from "@/i18n";
import { timeOfDay } from "@/lib/dayTime";
import { Block, NotYet, Row } from "../Block";
import type { PartProps } from "../parts";
import { lastHeard, sensedRows, sensedShort } from "./sheet";

/** With so many messages it is sure that the last whole sheet is among them. */
const MESSAGES = 100;
/** So many of them are shown word for word beside the chat. */
const LATEST = 5;

export function Senses({ sessionId, name, newest, size }: Readonly<PartProps>) {
  const [all, setAll] = useState(false);
  const [open, setOpen] = useState(false);
  const lines = useId();
  const read = useQuery({
    queryKey: keys.heinzel.heard(sessionId, newest),
    queryFn: () => unwrap(api.GET("/heinzel/heard", { params: { query: { session_id: sessionId, limit: MESSAGES } } })),
    placeholderData: (previous) => previous,
    retry: false,
  });
  if (!read.data)
    return (
      <Block title={t("senses.title", { name })}>
        <NotYet read={read} failed={t("inside.failed")} />
      </Block>
    );
  const { heard, now, as_of: asOf } = read.data;
  const known = lastHeard(heard);
  const rows = sensedRows(now ?? {}, known);
  const last = heard[0]?.at;
  const shown = size === "page" ? heard : heard.slice(0, LATEST);
  return (
    <Block title={t("senses.title", { name })}>
      <Row
        icon={Eye}
        title={sensedShort(now ?? {}) || t("senses.notYet")}
        expanded={all}
        onClick={() => setAll((was) => !was)}
      />
      {all && (
        <div className="flex flex-col gap-2">
          <p className="text-xs text-muted-foreground">
            {asOf ? t("senses.asOf", { time: timeOfDay(asOf) }) : t("senses.notYet")}{" "}
            {last ? t("senses.told", { time: timeOfDay(last) }) : t("senses.neverTold")}
          </p>
          <dl className="flex flex-col gap-2 text-sm">
            {rows.map((row) => (
              <div key={row.key} data-sense={row.key} className="grid grid-cols-[6.5rem_minmax(0,1fr)] gap-x-3">
                <dt className="text-muted-foreground">{row.label}</dt>
                <dd className="min-w-0 [overflow-wrap:anywhere]">
                  {row.now}
                  {row.heard && (
                    <span className="block text-xs text-muted-foreground">
                      {t("senses.changed", { was: row.heard })}
                    </span>
                  )}
                  {row.asked && (
                    <span className="block text-xs text-muted-foreground">{t("senses.asked", { name })}</span>
                  )}
                </dd>
              </div>
            ))}
          </dl>
          {heard.length > 0 && (
            <div className="flex flex-col gap-2">
              <MoreLine open={open} aria-controls={lines} onClick={() => setOpen((was) => !was)} className="self-start">
                {t("senses.words")}
              </MoreLine>
              {open && <p className="text-xs text-muted-foreground">{t("senses.goes")}</p>}
              <ul id={lines} className="flex flex-col gap-2 empty:hidden">
                {open &&
                  shown.map(({ at, lines: said }) => (
                    <li key={at} className="flex flex-col gap-1">
                      <span className="text-xs text-muted-foreground">{t("senses.at", { time: timeOfDay(at) })}</span>
                      {said.map((line) => (
                        <span
                          key={line}
                          className="rounded-md bg-muted px-3 py-2 font-mono text-xs [overflow-wrap:anywhere]"
                        >
                          {line}
                        </span>
                      ))}
                    </li>
                  ))}
              </ul>
            </div>
          )}
        </div>
      )}
    </Block>
  );
}
