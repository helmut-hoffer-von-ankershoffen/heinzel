// What single Heinzels noted about the person, to tick what all of them shall know. Nothing is ticked beforehand, and
// "Not now" keeps it closed until there is something new.
import { useId, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { reasonOf } from "@/heinzel/jobs/JobAsks";
import { t } from "@/i18n";
import { type KnownLine, useMoveNoted, useNoted } from "./queries";

const SEEN = "hz.profile.noted";
const nameOf = ({ heinzel, line }: KnownLine) => `${heinzel}\n${line}`;

/** A line by a number alone: its words are the person's own and are not kept in the browser. */
function numberOf(line: KnownLine): number {
  let sum = 5381;
  for (const letter of nameOf(line)) sum = (Math.imul(sum, 33) ^ (letter.codePointAt(0) ?? 0)) >>> 0;
  return sum;
}

function putAway(): number[] {
  try {
    const kept: unknown = JSON.parse(localStorage.getItem(SEEN) ?? "[]");
    return Array.isArray(kept) ? kept.filter((one) => typeof one === "number") : [];
  } catch {
    return [];
  }
}

function putAwayNow(lines: KnownLine[]) {
  try {
    localStorage.setItem(SEEN, JSON.stringify(lines.map(numberOf)));
  } catch {
    // Storage blocked: it is closed until the page is opened again.
  }
}

/** `version`: the profile on the screen. `writing`: words nobody has saved yet, which a move would pass over. */
export function Noted({ version, writing }: Readonly<{ version: string; writing: boolean }>) {
  const lines = useNoted().data?.lines ?? [];
  const [away, setAway] = useState(putAway);
  const [open, setOpen] = useState(false);
  const [ticked, setTicked] = useState<ReadonlySet<string>>(new Set());
  const [moved, setMoved] = useState(false);
  const move = useMoveNoted();
  const id = useId();
  const box = useRef<HTMLParagraphElement>(null);
  const chosen = lines.filter((line) => ticked.has(nameOf(line)));
  if (lines.length === 0 || lines.every((line) => away.includes(numberOf(line))))
    return moved ? (
      <p ref={box} tabIndex={-1} role="status" className="text-sm text-muted-foreground outline-none">
        {t("mine.noted.moved")}
      </p>
    ) : null;
  const heinzels = new Set(lines.map(({ heinzel }) => heinzel)).size;
  const things = lines.length === 1 ? t("mine.noted.thing1") : t("mine.noted.things", { count: lines.length });
  const tick = (name: string) =>
    setTicked((now) => {
      const next = new Set(now);
      if (!next.delete(name)) next.add(name);
      return next;
    });
  return (
    <Card className="flex flex-col gap-3 text-sm">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <p ref={box} tabIndex={-1} className="min-w-0 flex-1 basis-56 outline-none">
          {moved && !open && <span role="status">{t("mine.noted.moved")} </span>}
          {heinzels === 1 ? t("mine.noted1", { things }) : t("mine.noted", { count: heinzels, things })}
        </p>
        <Button data-pane-action type="button" aria-expanded={open} aria-controls={id} onClick={() => setOpen(!open)}>
          {t("mine.noted.look")}
        </Button>
      </div>
      <div id={id} hidden={!open} className="flex flex-col gap-3">
        <p className="text-muted-foreground">{t("mine.noted.how")}</p>
        <ul className="flex flex-col divide-y divide-border">
          {lines.map((line) => {
            const name = nameOf(line);
            return (
              <li key={name}>
                <label className="flex min-h-11 cursor-pointer items-start gap-3 py-2.5">
                  <input
                    type="checkbox"
                    className="mt-0.5 size-4 shrink-0 accent-primary"
                    checked={ticked.has(name)}
                    onChange={() => tick(name)}
                  />
                  <span className="min-w-0 flex-1 [overflow-wrap:anywhere]">
                    {line.words}
                    <span className="block text-xs text-muted-foreground">
                      {line.name}
                      {line.marked && <span className="text-warn"> · {t("mine.noted.marked")}</span>}
                    </span>
                  </span>
                </label>
              </li>
            );
          })}
        </ul>
        {move.isError && <p role="alert">{t("mine.failed", { reason: reasonOf(move.error) })}</p>}
        {writing && <p className="text-muted-foreground">{t("mine.noted.first")}</p>}
        <div className="flex flex-wrap gap-2">
          <Button
            data-pane-action
            type="button"
            variant="solid"
            disabled={chosen.length === 0 || writing || move.isPending}
            onClick={() =>
              move.move(chosen, version, () => {
                setTicked(new Set());
                setOpen(false);
                setMoved(true);
                requestAnimationFrame(() => box.current?.focus());
              })
            }
          >
            {t("mine.noted.move")}
          </Button>
          <Button
            data-pane-action
            type="button"
            onClick={() => {
              putAwayNow(lines);
              setAway(lines.map(numberOf));
              setMoved(false);
            }}
          >
            {t("mine.noted.later")}
          </Button>
        </div>
      </div>
    </Card>
  );
}
