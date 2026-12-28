// "What NAME goes by", in "Customize": all that says how it works, in the order it counts. First your profile, hz's
// rules, what it is there for, what it learned and its skills; then each folder with its instruction files, which are
// read word for word, switched off, or, when somebody else changed one, taken with a yes.
import { ChevronRight } from "lucide-react";
import { type ReactNode, useEffect, useId, useRef, useState } from "react";
import { useNavigate } from "react-router";
import { NotYet } from "@/chat/inside/Block";
import { toTop } from "@/chat/inside/holdPlace";
import { LINES, type PartProps } from "@/chat/inside/parts";
import { NavRow } from "@/components/ui/nav-row";
import { reasonOf } from "@/heinzel/jobs/JobAsks";
import { SKILLS } from "@/heinzel/skills/words";
import { t } from "@/i18n";
import { useCalendarZone } from "@/layout/agenda";
import { FileRow, refOf } from "./FileRow";
import { FileText } from "./FileText";
import { type All, changedWords, type Row, sizeWords, useGoesBy, usePressFile } from "./list";

const LIST =
  "flex flex-col divide-y divide-border overflow-hidden rounded-xl border border-border bg-card text-sm @lg:text-base";

type Props = Pick<PartProps, "sessionId" | "name" | "newest" | "leave"> & {
  /** An address leads here. */
  opened: boolean;
  openRow: (what: string) => void;
};

export function GoesBy({ sessionId, name, newest, leave, opened, openRow }: Readonly<Props>) {
  const read = useGoesBy(sessionId, newest);
  const id = useId();
  const heading = useRef<HTMLHeadingElement>(null);
  const there = read.data !== undefined;
  // A link leads here once it is read: before that its place would move.
  useEffect(() => {
    if (!opened || !there || !heading.current) return;
    toTop(heading.current);
    heading.current.focus({ preventScroll: true });
  }, [opened, there]);
  return (
    <section aria-labelledby={id} data-goes-by="" className="flex flex-col gap-3">
      <h2 id={id} ref={heading} tabIndex={-1} className="text-base font-semibold outline-none">
        {t("goesBy.title", { name })}
      </h2>
      {read.data ? (
        <Things all={read.data} {...{ name, newest, leave, openRow }} />
      ) : (
        <NotYet read={read} failed={t("goesBy.failed", { name })} />
      )}
    </section>
  );
}

function Things({
  all,
  name,
  newest,
  leave,
  openRow,
}: Pick<Props, "name" | "newest" | "leave" | "openRow"> & { all: All }) {
  const press = usePressFile(all.session_id, newest);
  const zone = useCalendarZone();
  const list = useRef<HTMLDivElement>(null);
  const [open, setOpen] = useState<{ ref: string; changes: boolean } | null>(null);
  const [left, setLeft] = useState<string | null>(null);
  const files = all.rows.filter(({ kind }) => kind === "file");
  const reading = files.find((row) => refOf(row) === open?.ref);
  useEffect(() => {
    if (left === null) return;
    // Back: the row one came from has the focus again.
    const rows = [...(list.current?.querySelectorAll<HTMLElement>("[data-ref]") ?? [])];
    const row = rows.find((one) => one.dataset.ref === left);
    row?.focus({ preventScroll: true });
    row?.scrollIntoView?.({ block: "nearest" });
    setLeft(null);
  }, [left]);
  const back = () => {
    setLeft(open?.ref ?? null);
    setOpen(null);
  };
  if (open && reading)
    return (
      <FileText
        key={open.ref}
        sessionId={all.session_id}
        name={name}
        row={reading}
        changes={open.changes}
        onBack={back}
        onYes={(yes) => {
          press.mutate(yes);
          back();
        }}
      />
    );
  const folders = [...new Set(files.map(({ folder }) => folder))];
  return (
    <div ref={list} className="flex flex-col gap-3">
      <p className="text-muted-foreground text-sm">{t("goesBy.first")}</p>
      <ul className={LIST}>
        {all.rows
          .filter(({ kind }) => kind !== "file")
          .map((row) => (
            <Own key={row.kind} {...{ row, name, zone, leave, openRow }} />
          ))}
      </ul>
      {folders.map((folder) => {
        const its = files.filter((row) => row.folder === folder);
        return (
          <Folder key={folder} title={t("goesBy.in", { folder: its[0]?.folder_name ?? "" })}>
            {its.map((row) => (
              <FileRow
                key={`${row.named_in}:${row.path}`}
                {...{ row, name, zone }}
                busy={press.isPending}
                onRead={(changes) => setOpen({ ref: refOf(row), changes })}
                onPress={(one) => press.mutate(one)}
              />
            ))}
          </Folder>
        );
      })}
      {all.closed.map(({ name: folder, why }) => (
        <p key={folder} className="text-sm">
          {folder}: {why}
        </p>
      ))}
      {files.length === 0 && all.closed.length === 0 && (
        <p className="text-sm">{t(all.folders > 0 ? "goesBy.noFiles" : "goesBy.noFolder", { name })}</p>
      )}
      {!all.whole && <p className="text-muted-foreground text-xs">{t("goesBy.notAll")}</p>}
      {press.isError && (
        <p role="alert" className="text-sm">
          {t("goesBy.pressFailed", { reason: reasonOf(press.error) })}
        </p>
      )}
    </div>
  );
}

function Folder({ title, children }: Readonly<{ title: string; children: ReactNode }>) {
  const id = useId();
  return (
    <section aria-labelledby={id} className="flex flex-col gap-2">
      <h3 id={id} className="font-medium text-sm [overflow-wrap:anywhere]">
        {title}
      </h3>
      <ul className={LIST}>{children}</ul>
    </section>
  );
}

const counted = (kind: "learned" | "skills", number: number | null): string =>
  number === 1 ? t(`goesBy.${kind}.one`) : t(`goesBy.${kind}.more`, { count: number ?? 0 });

/** What a row that is no file says below its name. */
function ownWords(row: Row, zone: string | undefined): string {
  if (row.kind === "rules") return t("goesBy.rules.says");
  if (row.kind === "file") return "";
  if (row.kind === "profile" && row.state === "off") return t("goesBy.profile.off");
  if (row.state === "none") return t(`goesBy.${row.kind}.none`);
  if (row.kind === "skills") return counted("skills", row.number);
  const size = row.kind === "learned" ? counted("learned", row.number) : sizeWords(row.letters);
  return [size, changedWords(row, zone)].filter(Boolean).join(" · ");
}

function Own({
  row,
  name,
  zone,
  leave,
  openRow,
}: Pick<Props, "name" | "leave" | "openRow"> & { row: Row; zone: string | undefined }) {
  const navigate = useNavigate();
  const to = (path: string) => leave(() => navigate(path));
  const go = {
    profile: to("/profile"),
    rules: null,
    role: null,
    learned: row.ref ? to(`/heinzel/note/${row.ref.replace(/^note:/, "")}`) : null,
    skills: (LINES as readonly string[]).includes("skills") ? () => openRow("skills") : to(SKILLS),
    file: null,
  }[row.kind];
  const words = (
    <span className="min-w-0 flex-1">
      <span className="block">{t(`goesBy.${row.kind as "profile"}`, { name })}</span>
      <span className="block text-muted-foreground text-xs [overflow-wrap:anywhere]">{ownWords(row, zone)}</span>
    </span>
  );
  return (
    <li className="px-3 py-1">
      {go ? (
        <NavRow onClick={go} className="-mx-2 w-[calc(100%+1rem)] py-1.5">
          {words}
          <ChevronRight aria-hidden className="size-4 shrink-0 text-icon" />
        </NavRow>
      ) : (
        <div className="flex min-h-11 items-center py-1.5">{words}</div>
      )}
    </li>
  );
}
