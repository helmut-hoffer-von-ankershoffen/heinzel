// The files and pictures in a note (ADR 0266): a picture is shown where it stands, any other file by its sign and name;
// a press opens either large, as files open in a chat. One that is not there says in words how it is.
import { useMutation, useQuery } from "@tanstack/react-query";
import { Download, FileX, RotateCcw } from "lucide-react";
import {
  createContext,
  lazy,
  type MouseEvent,
  type ReactNode,
  Suspense,
  useCallback,
  useContext,
  useMemo,
  useRef,
  useState,
} from "react";
import { ThingSign } from "@/chat/add/AddedRow";
import { sizeOf } from "@/chat/add/size";
import type { ThingKind } from "@/chat/add/types";
import { saveFile } from "@/chat/at/save";
import { PaneAction } from "@/components/PaneActions";
import { type OwnParts, PlacedLink, PlainLink, PlainPicture, textOf } from "@/components/Prose";
import { Button } from "@/components/ui/button";
import { when } from "@/heinzel/page/when";
import { reasonOf } from "@/heinzel/press";
import { t } from "@/i18n";
import { fileAt } from "./fileLinks";
import { type NoteFile, sharedFile, useBringBackFile, wholeNoteFile } from "./queries";

const BigView = lazy(() => import("@/chat/add/BigView"));
const KINDS: [RegExp, ThingKind][] = [
  [/\.(?:jpe?g|png|webp|heic|heif|gif|tiff?|bmp|svg|avif)$/i, "picture"],
  [/\.pdf$/i, "pdf"],
  [/\.(?:csv|tsv|xlsx?|ods|numbers)$/i, "table"],
  [/\.(?:txt|md|rtf|docx?|odt|pages)$/i, "text"],
];

/** What kind of file it is, by the end of its name: hz has not opened it yet. */
export const FileSign = ({ path, className }: { path: string; className?: string }) => (
  <ThingSign kind={KINDS.find(([ending]) => ending.test(path))?.[1] ?? "file"} className={className} />
);

const nameOf = ({ path }: NoteFile) => path.split("/").at(-1) ?? path;

type Around = { files: readonly NoteFile[]; place: string; marked: boolean; look: (file: NoteFile) => void };
const InNote = createContext<Around>({ files: [], place: "", marked: false, look: () => {} });

type NoteFilesProps = {
  files: readonly NoteFile[];
  /** The workspace the note was written in. */
  place: string;
  /** Whether somebody else's words may be in it: then its links say where they lead. */
  marked: boolean;
  children: ReactNode;
};

/** Around the text of a note: its files, and the large view of the one that was pressed. */
export function NoteFiles({ files, place, marked, children }: Readonly<NoteFilesProps>) {
  const [looked, setLooked] = useState<NoteFile | null>(null);
  const opener = useRef<HTMLElement | null>(null);
  const look = useCallback((file: NoteFile) => {
    opener.current = document.activeElement as HTMLElement | null;
    setLooked(file);
  }, []);
  const around = useMemo(() => ({ files, place, marked, look }), [files, place, marked, look]);
  return (
    <InNote value={around}>
      {children}
      {looked && (
        <Suspense fallback={null}>
          <BigView
            thing={{ id: looked.path, name: nameOf(looked) }}
            shared={{
              path: looked.path,
              changed: looked.changed ?? "",
              line: t("note.file.changed", {
                size: sizeOf(looked.size ?? 0),
                when: when(looked.changed ?? null) ?? "",
              }),
            }}
            opener={opener}
            onClose={() => setLooked(null)}
          >
            <Save file={looked} />
          </BigView>
        </Suspense>
      )}
    </InNote>
  );
}

function Save({ file }: { file: NoteFile }) {
  const save = useMutation({ mutationFn: async () => saveFile(await wholeNoteFile(file.path), nameOf(file)) });
  return (
    <div className="flex shrink-0 flex-wrap items-center gap-2">
      <PaneAction icon={Download} disabled={save.isPending} onClick={() => save.mutate()}>
        {t("note.file.save")}
      </PaneAction>
      {save.isError && <p role="alert">{t("notes.failed", { reason: reasonOf(save.error) })}</p>}
    </div>
  );
}

/** A press on a file that stands in the words of a link opens the file, and not the link too. */
const useLook = (file: NoteFile) => {
  const { look } = useContext(InNote);
  return (event: MouseEvent) => {
    event.preventDefault();
    event.stopPropagation();
    look(file);
  };
};

const Renamed = ({ file }: { file: NoteFile }) =>
  file.renamed && (
    <span className="text-muted-foreground text-xs"> ({t("note.file.renamed", { path: file.path })})</span>
  );

function Linked({ file, words }: { file: NoteFile; words: string }) {
  const open = useLook(file);
  const name = nameOf(file);
  return (
    <>
      <Button
        type="button"
        aria-label={t("note.file.open", { name: words === name ? name : `${words}, ${name}` })}
        onClick={open}
        className="my-0.5 inline-flex h-auto max-w-full gap-1.5 px-2 py-1 text-left align-middle font-medium pointer-coarse:min-h-11"
      >
        <FileSign path={file.path} className="size-4" />
        <span className="min-w-0 [overflow-wrap:anywhere]">{words}</span>
      </Button>
      <Renamed file={file} />
    </>
  );
}

function Picture({ file, words }: { file: NoteFile; words: string }) {
  const open = useLook(file);
  const view = useQuery(sharedFile(file.path, file.changed ?? "", 1, "small"));
  if (view.isError)
    return (
      <>
        <Linked file={file} words={words} />
        <span className="text-muted-foreground text-xs"> {reasonOf(view.error)}</span>
      </>
    );
  return (
    <>
      <Button
        type="button"
        aria-label={t("note.file.open", { name: words })}
        onClick={open}
        className="my-2 block h-auto w-fit max-w-full overflow-hidden p-0"
      >
        {view.data?.picture ? (
          <img
            src={`data:image/jpeg;base64,${view.data.picture}`}
            alt={words}
            width={view.data.width ?? undefined}
            height={view.data.height ?? undefined}
            className="h-auto max-h-[70dvh] w-auto max-w-full object-contain"
          />
        ) : (
          <span className="grid h-48 w-64 max-w-full place-items-center">
            <FileSign path={file.path} />
          </span>
        )}
      </Button>
      <Renamed file={file} />
    </>
  );
}

/** A file that can't be opened: its name, and in words why. */
function NotHere({ file, words }: { file: NoteFile; words: string }) {
  const { place } = useContext(InNote);
  const back = useBringBackFile();
  if (file.how === "here") return null;
  const { back: number } = file;
  return (
    <span className="my-0.5 inline-flex max-w-full flex-wrap items-center gap-x-2 rounded-lg border border-border border-dashed px-2 py-1 align-middle text-sm">
      <span className="inline-flex min-w-0 max-w-full items-center gap-1.5 font-medium">
        <FileX aria-hidden className="size-4 shrink-0 text-icon" />
        <span className="min-w-0 [overflow-wrap:anywhere]">{words}</span>
      </span>
      <span className="min-w-0 text-muted-foreground [overflow-wrap:anywhere]">
        {t(`note.file.${file.how}`, { paths: file.others?.join(", ") ?? "", place })}
      </span>
      {typeof number === "number" && (
        <Button
          type="button"
          variant="ghost"
          size="sm"
          className="pointer-coarse:min-h-11"
          aria-label={t("note.file.bringBackIt", { name: nameOf(file) })}
          disabled={back.isPending}
          onClick={(event) => {
            event.preventDefault();
            event.stopPropagation();
            back.mutate(number);
          }}
        >
          <RotateCcw aria-hidden />
          {t("note.file.bringBack")}
        </Button>
      )}
      {back.isError && <span role="alert">{t("notes.failed", { reason: reasonOf(back.error) })}</span>}
    </span>
  );
}

function AFile({ file, words, shows }: { file: NoteFile; words: string; shows: boolean }) {
  if (file.how !== "here") return <NotHere file={file} words={words} />;
  return shows && file.picture ? <Picture file={file} words={words} /> : <Linked file={file} words={words} />;
}

/** What a note draws itself: its files. Every other link and picture is as in any text, or as on a card. */
export const FILE_PARTS: OwnParts = {
  a: ({ href, children }) => {
    const { files, marked } = useContext(InNote);
    const file = fileAt(href, files);
    if (file) return <AFile file={file} words={textOf(children)} shows={false} />;
    const Other = marked ? PlacedLink : PlainLink;
    return <Other href={href}>{children}</Other>;
  },
  img: ({ src, alt }) => {
    const { files, marked } = useContext(InNote);
    const file = fileAt(typeof src === "string" ? src : undefined, files);
    if (file) return <AFile file={file} words={alt || nameOf(file)} shows />;
    return marked ? null : <PlainPicture src={src} alt={alt} />;
  },
};
