// The three lists of "Done". Beside the chat stand the latest few and the way to all of it; on the page one can search
// them and go back to the first day.
import { ListTree } from "lucide-react";
import { type ReactNode, useId, useState } from "react";
import type { SchemaDoneAnswer } from "@/api/schema";
import { SearchField } from "@/components/ui/search-field";
import { Switch } from "@/components/ui/switch";
import { t } from "@/i18n";
import { Block, NotYet, Row } from "../Block";
import type { PartProps } from "../parts";
import { CallList } from "./CallRow";
import { FileRow } from "./FileRow";
import { Older, Quiet } from "./Pieces";
import { isMissing, piecesOf, useCalls, useFiles, useRested, useWorks } from "./read";
import { WorkRow } from "./WorkRow";
import { forWhat, when } from "./words";

const FEW = 5;

type Read = Parameters<typeof Older>[0]["read"] & { error: unknown; data: unknown };

/** A list with its heading, or what stands in its place while there is none. */
function List({
  title,
  read,
  props: { size, toAll },
  count,
  searching,
  empty,
  tools,
  older,
  children,
}: Readonly<{
  title: string;
  read: Read;
  props: PartProps;
  count: number;
  searching: boolean;
  empty: string;
  /** What narrows the list, on the page. */
  tools: ReactNode;
  older?: ReactNode;
  children: ReactNode;
}>) {
  if (isMissing(read.error)) return null;
  const page = size === "page";
  const nothing = count === 0 && !read.hasNextPage;
  return (
    <Block title={title}>
      {page && (searching || !nothing) && read.data !== undefined && tools}
      {read.data === undefined ? (
        <NotYet read={read} failed={t("done.unread")} />
      ) : (
        <>
          {nothing && <p className="text-sm text-muted-foreground">{searching ? t("done.noneFound") : empty}</p>}
          {children}
          {page && (older ?? <Older read={read} />)}
          {!page && toAll && !nothing && <Row icon={ListTree} title={t("done.all")} onClick={toAll} />}
        </>
      )}
    </Block>
  );
}

export function Files(props: Readonly<PartProps>) {
  const { sessionId, name, retired, size } = props;
  const [typed, setTyped] = useState("");
  const words = useRested(typed);
  const read = useFiles(sessionId, words);
  const pieces = piecesOf(read.data);
  if (pieces[0]?.able === false) return null;
  const files = pieces.flatMap((piece) => piece.files ?? []);
  return (
    <List
      title={t("done.files")}
      read={read}
      props={props}
      count={files.length}
      searching={words !== ""}
      empty={t(retired ? "done.files.noneRetired" : "done.files.none", { name })}
      tools={
        <SearchField
          label={t("done.files.find")}
          placeholder={t("done.files.find")}
          value={typed}
          maxLength={200}
          onChange={(event) => setTyped(event.target.value)}
        />
      }
    >
      <ul className="flex flex-col">
        {(size === "page" ? files : files.slice(0, FEW)).map((file) => (
          <FileRow key={file.id} sessionId={sessionId} file={file} retired={retired} />
        ))}
      </ul>
    </List>
  );
}

export function Works(props: Readonly<PartProps>) {
  const { sessionId, name, retired, size } = props;
  const [typed, setTyped] = useState("");
  const words = useRested(typed);
  const read = useWorks(sessionId, words);
  const works = piecesOf(read.data).flatMap((piece) => piece.works ?? []);
  return (
    <List
      title={t("done.work")}
      read={read}
      props={props}
      count={works.length}
      searching={words !== ""}
      empty={t("done.work.none", { name })}
      tools={
        <SearchField
          label={t("done.work.find")}
          placeholder={t("done.work.find")}
          value={typed}
          maxLength={200}
          onChange={(event) => setTyped(event.target.value)}
        />
      }
    >
      <ul className="flex flex-col">
        {(size === "page" ? works : works.slice(0, FEW)).map((work) => (
          <WorkRow key={work.id} sessionId={sessionId} work={work} retired={retired} />
        ))}
      </ul>
    </List>
  );
}

/** The pieces in one, where an answer may begin in one piece and end in the next. */
function together(pieces: SchemaDoneAnswer[]): SchemaDoneAnswer[] {
  const found: SchemaDoneAnswer[] = [];
  for (const answer of pieces) {
    const last = found.at(-1);
    if (last && last.why.turn === answer.why.turn)
      found[found.length - 1] = { ...last, calls: [...answer.calls, ...last.calls] };
    else found.push(answer);
  }
  return found;
}

/** The latest calls, still under their answers. */
function latest(answers: SchemaDoneAnswer[]): SchemaDoneAnswer[] {
  let left = FEW;
  return answers.flatMap((answer) => {
    if (left <= 0) return [];
    const calls = answer.calls.slice(-left);
    left -= calls.length;
    return [{ ...answer, calls }];
  });
}

export function Calls(props: Readonly<PartProps>) {
  const { sessionId, name, size } = props;
  const [typed, setTyped] = useState("");
  const [tool, setTool] = useState("");
  const [failed, setFailed] = useState(false);
  const words = useRested(typed);
  const failedLabel = useId();
  const read = useCalls(sessionId, words, tool, failed);
  const pieces = piecesOf(read.data);
  const all = together(pieces.flatMap((piece) => piece.answers ?? []));
  const lookedTo = pieces.at(-1)?.looked_to;
  return (
    <List
      title={t("done.calls")}
      read={read}
      props={props}
      count={all.length}
      searching={words !== "" || tool !== "" || failed}
      empty={t("done.calls.none", { name })}
      tools={
        <div className="flex flex-col gap-2">
          <SearchField
            label={t("done.calls.find")}
            placeholder={t("done.calls.find")}
            value={typed}
            maxLength={200}
            onChange={(event) => setTyped(event.target.value)}
          />
          <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
            <select
              aria-label={t("done.calls.tool")}
              value={tool}
              onChange={(event) => setTool(event.target.value)}
              className="min-h-8 max-w-full min-w-0 rounded-lg bg-input px-2 text-sm pointer-coarse:min-h-11"
            >
              <option value="">{t("done.calls.every")}</option>
              {(pieces[0]?.tools ?? []).map(({ tool, title, calls }) => (
                <option key={tool} value={tool}>
                  {t("done.calls.tools", { title, count: calls })}
                </option>
              ))}
            </select>
            <span className="flex items-center gap-2 text-sm">
              <Switch labelledBy={failedLabel} on={failed} disabled={false} onToggle={() => setFailed(!failed)} />
              <span id={failedLabel}>{t("done.calls.failedOnly")}</span>
            </span>
          </div>
        </div>
      }
      older={
        lookedTo ? (
          <>
            <Quiet>{t("done.lookedTo", { when: when(lookedTo) })}</Quiet>
            <Older read={read} label={t("done.lookFurther")} />
          </>
        ) : undefined
      }
    >
      <ol className="flex flex-col gap-3">
        {(size === "page" ? all : latest(all)).map(({ why, calls }) => (
          <li key={`${why.turn}-${calls[0]?.id}`} className="flex flex-col">
            <Quiet>{forWhat(why)}</Quiet>
            <CallList sessionId={sessionId} calls={calls} />
          </li>
        ))}
      </ol>
    </List>
  );
}
