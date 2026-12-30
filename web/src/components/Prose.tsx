// Markdown as the app shows it, GitHub-flavoured (remark-gfm): headings, emphasis, strikethrough, inline and fenced
// code, quotes, nested and task lists, tables, rules, links and line breaks, in the theme's tokens. The chat's answers,
// the changelog and help all use it. No raw HTML is rendered; links go only to http(s), mailto or a screen of the app;
// images are not loaded (the CSP and your privacy), they show as a link with their alt text, as a terminal would. The
// one exception: a change-log screenshot this app ships itself under /changelog-media/ (same origin, `img-src 'self'`),
// with alt text, shown as a thumbnail that enlarges in a dialog. A fenced block of Mermaid is drawn (./diagram). A
// picture that hz keeps for a chat (`picture:`) is drawn by an answer alone (`chat/answer/Picture`).
import { ArrowLeft, ArrowRight, Check, Copy, ExternalLink, SquareTerminal, X } from "lucide-react";
import {
  type ComponentProps,
  createContext,
  isValidElement,
  memo,
  type ReactNode,
  type RefObject,
  useContext,
  useLayoutEffect,
  useRef,
  useState,
} from "react";
import { createPortal } from "react-dom";
import Markdown, { type Components, defaultUrlTransform } from "react-markdown";
import { Link } from "react-router";
import remarkGfm from "remark-gfm";
import { runSuggested, suggestedAction } from "@/components/CommandActions";
import { Diagram } from "@/components/diagram/Diagram";
import { growingText, pieces } from "@/components/growingText";
import { PaneAction, PaneChrome } from "@/components/PaneActions";
import { useSettingsTarget } from "@/components/SettingsShortcut";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { cn } from "@/lib/utils";
import { parseChatLink } from "@/native/contract";

const OUTSIDE = /^(https?:|mailto:)/i;
const THIS_COMPUTER = /^(localhost|127(\.\d+){3}|\[::1\])$/;

const target = (href: string): URL | null => (URL.canParse(href, origin()) ? new URL(href, origin()) : null);
const origin = () => window.location.origin;

/**
 * Whether opening `href` writes into a chat in the person's name (`#chat=…&text=…`, ADR 0170). The person's own
 * Shortcuts may do that, a link in a text never: a stranger or a model wrote it. On any host, for hz has several names.
 */
const speaks = (href: string): boolean => parseChatLink(target(href)?.hash ?? "") !== null;

/** Where an outside link leads, unless its words are that very place already. */
function placeOf(href: string, words: string): string | null {
  const url = target(href);
  if (!url) return null;
  if (url.protocol === "mailto:") return url.pathname === words.trim() ? null : url.pathname;
  const said = words
    .trim()
    .replace(/^https?:\/\//i, "")
    .split(/[/?#]/)[0];
  return said?.toLowerCase() === url.host ? null : url.host;
}
/** A change-log screenshot the app serves itself: /changelog-media/<version>/<name>.png, nothing else. */
const CHANGELOG_MEDIA = /^\/changelog-media\/\d+\.\d+\.\d+\/[a-z0-9][a-z0-9.-]{0,79}\.png$/;
const SHELLS = new Set(["sh", "bash", "shell", "zsh", "console", "terminal"]);

/** The text of a rendered node tree, e.g. a code block's children. */
export function textOf(node: ReactNode): string {
  if (typeof node === "string" || typeof node === "number") return String(node);
  if (Array.isArray(node)) return node.map(textOf).join("");
  if (isValidElement<{ children?: ReactNode }>(node)) return textOf(node.props.children);
  return "";
}

/** What the icon beside a command that runs says it does. */
const RUN_LABELS = {
  here: { title: "run.here", aria: "run.hereAria" },
  run: { title: "run.label", aria: "run.aria" },
} as const;

/** Whether a text has come to its end, is still being written, or was cut off before it was whole. */
export type ProseState = "whole" | "writing" | "cut";

/** Whether what `box` holds is wider than it, and whether its first column is narrow enough to stay while it scrolls. */
function useWide(box: RefObject<HTMLElement | null>): { wide: boolean; stays: boolean } {
  const [seen, setSeen] = useState({ wide: false, stays: false });
  useLayoutEffect(() => {
    const element = box.current;
    if (!element || typeof ResizeObserver === "undefined") return;
    const measure = () => {
      const wide = element.scrollWidth > element.clientWidth + 1;
      const first = element.querySelector<HTMLElement>("th, td")?.offsetWidth ?? 0;
      const stays = wide && first > 0 && first < element.clientWidth * 0.4;
      setSeen((before) => (before.wide === wide && before.stays === stays ? before : { wide, stays }));
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(element);
    if (element.firstElementChild) observer.observe(element.firstElementChild);
    return () => observer.disconnect();
  }, [box]);
  return seen;
}

/** How many columns of a table stand wholly or partly behind its right edge, asked anew as it scrolls. */
function useColumnsBehind(box: RefObject<HTMLElement | null>, wide: boolean): number {
  const [behind, setBehind] = useState(0);
  useLayoutEffect(() => {
    const element = box.current;
    if (!element || !wide) return;
    const count = () => {
      const edge = element.getBoundingClientRect().left + element.clientWidth + 1;
      const cells = element.querySelectorAll("tr:first-child > :is(th, td)");
      const row = [...cells].filter((cell) => cell.parentElement === cells[0]?.parentElement);
      setBehind(row.filter((cell) => cell.getBoundingClientRect().right > edge).length);
    };
    count();
    const observer = new ResizeObserver(count);
    observer.observe(element);
    if (element.firstElementChild) observer.observe(element.firstElementChild);
    element.addEventListener("scroll", count, { passive: true });
    return () => {
      observer.disconnect();
      element.removeEventListener("scroll", count);
    };
  }, [box, wide]);
  return behind;
}

/** A table that scrolls in itself: a narrow first column stays in view, and a button says how many more columns there
 * are and goes there. It stands at the table's end, and at the screen's where the table goes on below it. */
function Table({ children }: { children?: ReactNode }) {
  const box = useRef<HTMLDivElement>(null);
  const { wide, stays } = useWide(box);
  const behind = useColumnsBehind(box, wide);
  const go = () => {
    const element = box.current;
    if (!element) return;
    const first = stays ? (element.querySelector<HTMLElement>("th, td")?.offsetWidth ?? 0) : 0;
    const calm = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const left = behind > 0 ? element.scrollLeft + element.clientWidth - first : 0;
    element.scrollTo({ left, behavior: calm ? "auto" : "smooth" });
  };
  return (
    <div className="my-2 min-w-0">
      <div
        ref={box}
        {...(wide ? { role: "region", "aria-label": t("prose.table"), tabIndex: 0 } : {})}
        data-wide={wide || undefined}
        className="max-w-full overflow-x-auto rounded"
      >
        <table
          className={cn(
            "min-w-full border-collapse text-ui-sm",
            stays &&
              "[&_:is(th,td):first-child]:sticky [&_:is(th,td):first-child]:left-0 [&_:is(th,td):first-child]:bg-background",
          )}
        >
          {children}
        </table>
      </div>
      {wide && (
        <Button
          type="button"
          variant="outline"
          size="sm"
          data-pane-action
          className="sticky bottom-1 mt-1 ml-auto flex w-fit bg-background"
          onClick={go}
        >
          {behind === 0 && <ArrowLeft aria-hidden />}
          {behind === 0
            ? t("prose.firstColumns")
            : behind === 1
              ? t("prose.moreColumn")
              : t("prose.moreColumns", { count: String(behind) })}
          {behind > 0 && <ArrowRight aria-hidden />}
        </Button>
      )}
    </div>
  );
}

/** Whether these words were written on this computer: a command from another one is not offered to this terminal. */
export const WrittenHere = createContext(true);

/**
 * A fenced code block: monospace, scrolling sideways, with Copy and, for a one-line shell command, a button. A model or
 * somebody outside wrote the text, so only a command known to only read runs at once; any other is put into the
 * terminal for the person to read and press Enter. One that may be half there never is: `rm -rf ~/old` is `rm -rf ~/`
 * while it is being written, and stays so in an answer that was cut off.
 */
export function CodeBlock({ code, language, state = "whole" }: { code: string; language: string; state?: ProseState }) {
  const [copied, setCopied] = useState(false);
  const box = useRef<HTMLPreElement>(null);
  const { wide } = useWide(box);
  const command = code.trim().replace(/^\$ /, "");
  const here = useContext(WrittenHere);
  const line = here && SHELLS.has(language) && command !== "" && !command.includes("\n");
  const runnable = line && state === "whole";
  const action = suggestedAction(command);
  const label = action === "put" ? undefined : RUN_LABELS[action];
  const copy = async () => {
    await navigator.clipboard.writeText(code);
    setCopied(true);
    window.setTimeout(() => setCopied(false), 1500);
  };
  return (
    <div className="group/code relative my-2 rounded-lg border border-border bg-muted">
      <pre
        ref={box}
        // Reached by the keyboard, too, when there is more of it to the right.
        {...(wide ? { role: "region", "aria-label": t("prose.code"), tabIndex: 0 } : {})}
        className="overflow-x-auto p-3 pr-14 font-mono text-ui-sm leading-relaxed"
      >
        <code>{code.replace(/\n$/, "")}</code>
      </pre>
      {
        line && !label && state === "writing" && (
          <div aria-hidden className="mb-1 h-8 pointer-coarse:h-11" />
        ) /* the button's place */
      }
      {runnable && !label && (
        // In words, not only an icon: it doesn't run anything, the person does.
        <Button
          variant="ghost"
          size="sm"
          data-pane-action
          className="mb-1 ml-1.5"
          onClick={() => runSuggested(command)}
          aria-label={t("run.putAria", { command })}
        >
          <SquareTerminal aria-hidden />
          {t("run.put")}
        </Button>
      )}
      <PaneChrome>
        {runnable && label && (
          <PaneAction
            ghost
            icon={SquareTerminal}
            onClick={() => runSuggested(command)}
            aria-label={t(label.aria, { command })}
            title={t(label.title)}
          >
            {t(label.title)}
          </PaneAction>
        )}
        {state !== "writing" && (
          <PaneAction
            ghost
            icon={copied ? Check : Copy}
            onClick={() => void copy()}
            aria-label={t("prose.copyCode")}
            title={copied ? t("copy.done") : t("copy.label")}
          >
            {t("prose.copyCode")}
          </PaneAction>
        )}
      </PaneChrome>
    </div>
  );
}

/** A change-log screenshot as a thumbnail; pressing it shows it full size in a modal dialog. */
function ChangelogShot({ src, alt }: { src: string; alt: string }) {
  const [open, setOpen] = useState(false);
  const opener = useRef<HTMLButtonElement>(null);
  return (
    <>
      <Button
        ref={opener}
        type="button"
        aria-label={t("prose.enlarge", { alt })}
        title={t("prose.enlarge", { alt })}
        onClick={() => setOpen(true)}
        className="my-1 block h-auto max-w-full rounded-md border border-border p-0"
      >
        <img src={src} alt={alt} loading="lazy" className="max-h-40 max-w-full rounded-md" />
      </Button>
      {open && <ShotDialog src={src} alt={alt} opener={opener} onClose={() => setOpen(false)} />}
    </>
  );
}

function ShotDialog({
  src,
  alt,
  opener,
  onClose,
}: {
  src: string;
  alt: string;
  opener: RefObject<HTMLButtonElement | null>;
  onClose: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  useLayoutEffect(() => {
    const element = dialog.current;
    if (element && !element.open) element.showModal();
    return () => {
      if (element?.open) element.close();
      opener.current?.focus();
    };
  }, [opener]);
  return createPortal(
    <dialog
      ref={dialog}
      aria-label={alt}
      className="viewport-overlay fixed z-(--layer-modal) m-0 flex max-h-none max-w-none items-center justify-center border-0 bg-transparent p-4 text-foreground backdrop:bg-black/50"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
      onCancel={(event) => {
        event.preventDefault();
        onClose();
      }}
    >
      <div className="relative max-w-full rounded-lg border border-border bg-background p-2">
        <img src={src} alt={alt} className="max-h-[80vh] max-w-full rounded-md" />
        <PaneChrome>
          <PaneAction ghost icon={X} onClick={onClose} aria-label={t("op.close")} title={t("op.close")}>
            {t("op.close")}
          </PaneAction>
        </PaneChrome>
      </div>
    </dialog>,
    document.body,
  );
}

type OutsideProps = { href: string; label?: string; className?: string; children?: ReactNode };
const Outside = ({ href, label, className = "text-primary underline", children }: OutsideProps) => (
  <a href={href} target="_blank" rel="noreferrer noopener" aria-label={label} className={className}>
    {children}
  </a>
);

/** The one link of a list's row, out of the app: the number at the end of a line of the changelog. `label` names it. */
export function RowLink({ href, label, children }: { href: string; label: string; children: string }) {
  if (!OUTSIDE.test(href) || speaks(href)) return children;
  return (
    <span data-row-actions="">
      <Outside href={href} label={label} className="whitespace-nowrap text-primary">
        {children}
      </Outside>
    </span>
  );
}

const SETTINGS = /^\/\?settings=([\w-]+)$/;
/** A page of the app; Settings opens over the page the link is on, so that a chat stays where it is. */
const Inside = ({ href, children }: { href: string; children?: ReactNode }) => {
  const section = SETTINGS.exec(href)?.[1];
  const over = useSettingsTarget(section ?? "");
  return (
    <Link to={section ? over : href} className="text-primary underline">
      {children}
    </Link>
  );
};

/** The language a fenced code block names. */
function languageOf(children: ReactNode): string {
  const child = Array.isArray(children) ? children[0] : children;
  const className = isValidElement<{ className?: string }>(child) ? (child.props.className ?? "") : "";
  return /language-([\w-]+)/.exec(className)?.[1]?.toLowerCase() ?? "";
}

/** Whether a fenced block still waits for its last line, as `openBlocks` found. */
const isOpen = (children: ReactNode): boolean => {
  const child = Array.isArray(children) ? children[0] : children;
  return isValidElement<{ "data-open"?: string }>(child) && child.props["data-open"] !== undefined;
};

/** A fenced block of a text in this state: a diagram is drawn as soon as it is whole, everything else is code. */
const fenced =
  (state: ProseState): Components["pre"] =>
  ({ children }) => {
    const language = languageOf(children);
    const block = <CodeBlock state={state} code={textOf(children)} language={language} />;
    return language === "mermaid" ? (
      <Diagram text={textOf(children)} open={isOpen(children)}>
        {block}
      </Diagram>
    ) : (
      block
    );
  };

/** A link as every text of the app has it: into the app, outside it, or only its words. */
export function PlainLink({ href = "", children }: { href?: string; children?: ReactNode }) {
  if (speaks(href)) return <span>{children}</span>;
  if (href.startsWith("#user-content-fnref-")) return null; // the arrow from a footnote back up: it leads nowhere here
  if (OUTSIDE.test(href)) return <Outside href={href}>{children}</Outside>;
  if (!href.startsWith("/") || href.startsWith("//")) return <span>{children}</span>;
  return <Inside href={href}>{children}</Inside>;
}

/** A picture is never loaded from where a text says: it is a link with its words. */
export function PlainPicture({ src, alt }: Pick<ComponentProps<"img">, "src" | "alt">) {
  if (typeof src === "string" && alt?.trim() && CHANGELOG_MEDIA.test(src)) return <ChangelogShot src={src} alt={alt} />;
  const label = t("prose.image", { alt: alt || t("prose.untitled") });
  return typeof src === "string" && OUTSIDE.test(src) ? <Outside href={src}>{label}</Outside> : <span>{label}</span>;
}

const components: Components = {
  a: PlainLink,
  img: PlainPicture,
  pre: fenced("whole"),
  table: Table,
  input: ({ checked }: ComponentProps<"input">) => (
    <input
      type="checkbox"
      checked={Boolean(checked)}
      disabled
      aria-label={t(checked ? "prose.ticked" : "prose.unticked")}
      className="mr-1.5 align-middle"
    />
  ),
};

/** An answer that is still being written: a link or a command that is only half there looks as it will, and does nothing. */
const growing: Components = {
  ...components,
  a: ({ href = "", children }) => (
    <span className={speaks(href) ? undefined : "text-primary underline"}>{children}</span>
  ),
  img: ({ alt }) => <span>{t("prose.image", { alt: alt || t("prose.untitled") })}</span>,
  pre: fenced("writing"),
};

/** An answer that was cut off: its last command may be half of one, so none of them is run from here. */
const cut: Components = {
  ...components,
  pre: fenced("cut"),
};
const IN_STATE: Record<ProseState, Components> = { whole: components, writing: growing, cut };

const STYLE =
  "min-w-0 break-words leading-relaxed [&_blockquote]:my-2 [&_blockquote]:border-l-2 [&_blockquote]:border-border [&_blockquote]:pl-3 [&_blockquote]:text-muted-foreground [&_del]:text-muted-foreground [&_h1]:mt-3 [&_h1]:mb-2 [&_h1]:text-xl [&_h1]:font-semibold [&_h2]:mt-3 [&_h2]:mb-1.5 [&_h2]:text-lg [&_h2]:font-semibold [&_h3]:mt-2 [&_h3]:mb-1 [&_h3]:font-medium [&_h4]:font-medium [&_hr]:my-3 [&_hr]:border-border [&_li]:my-0.5 [&_ol]:list-decimal [&_ol]:pl-5 [&_p]:my-1.5 [&_strong]:font-semibold [&_tr]:border-b [&_tr]:border-border [&_tbody_tr:last-child]:border-b-0 [&_td]:min-w-20 [&_td]:px-2 [&_td]:py-1.5 [&_td]:align-top [&_th]:min-w-20 [&_th]:px-2 [&_th]:py-1.5 [&_th]:text-left [&_th]:font-semibold [&_ul]:list-disc [&_ul]:pl-5 [&_li>ul]:my-0 [&_li>ol]:my-0 [&_.contains-task-list]:list-none [&_.contains-task-list]:pl-1 [&_:not(pre)>code]:rounded [&_:not(pre)>code]:bg-muted [&_:not(pre)>code]:px-1 [&_:not(pre)>code]:font-mono [&_:not(pre)>code]:text-[0.9em]";

const Subheading = ({ children }: { children?: ReactNode }) => <p className="mt-3 font-semibold">{children}</p>;

/**
 * A link in a report that was written after a stranger's mail was read: it says where it leads, and it leads nowhere in
 * hz itself, only its words stay.
 */
export function PlacedLink({ href = "", children }: { href?: string; children?: ReactNode }) {
  const url = target(href);
  if (!OUTSIDE.test(href) || !url || speaks(href) || url.origin === origin() || THIS_COMPUTER.test(url.hostname))
    return <span>{children}</span>;
  const place = placeOf(href, textOf(children));
  return (
    <>
      <Outside href={href}>{children}</Outside>
      {place && <span className="text-muted-foreground"> ({place})</span>}
    </>
  );
}

/** What any text shows for a picture: its words, or the link to it. */
export const PlainImage = components.img as (props: ComponentProps<"img">) => ReactNode;

/** For a text on a card: its headings are lines of the card, no outline of their own, and code is only text, but a
 * diagram is drawn. */
const small: Components = {
  ...components,
  a: PlacedLink,
  pre: ({ children }) =>
    languageOf(children) === "mermaid" ? (
      <Diagram text={textOf(children)} open={isOpen(children)}>
        <p className="whitespace-pre-wrap [overflow-wrap:anywhere]">{textOf(children).trim()}</p>
      </Diagram>
    ) : (
      children
    ),
  ...Object.fromEntries(["h1", "h2", "h3", "h4", "h5", "h6"].map((name) => [name, Subheading])),
};
const SMALL =
  "a blockquote br code del em h1 h2 h3 h4 h5 h6 hr input li ol p pre strong table tbody td th thead tr ul".split(" ");

/** For a file somebody opens: read as Markdown, with nothing in it to run and no link into hz. */
export const OF_A_FILE: Record<ProseState, Components> = Object.fromEntries(
  (["whole", "writing", "cut"] as const).map((state) => [state, { ...cut, a: PlacedLink }]),
) as Record<ProseState, Components>;

/** An outside link in an answer: its words, the sign that it leaves hz, and the place, unless its words say it. */
function AnswerLink({ href = "", children }: { href?: string; children?: ReactNode }) {
  if (!OUTSIDE.test(href) || speaks(href)) return <PlainLink href={href}>{children}</PlainLink>;
  return (
    <WithPlace href={href} words={textOf(children)}>
      <Outside href={href}>
        {children}
        <Leaves />
      </Outside>
    </WithPlace>
  );
}
const Leaves = () => <ExternalLink aria-hidden className="ml-0.5 inline size-3 align-baseline" />;
function WithPlace({ href, words, children }: { href: string; words: string; children: ReactNode }) {
  const place = placeOf(href, words);
  return (
    <>
      {children}
      {place && <span className="text-xs text-muted-foreground"> {place}</span>}
    </>
  );
}

/** The same while the answer is still being written: as wide, so that nothing moves at its end, and it leads nowhere. */
function AnswerLinkToBe({ href = "", children }: { href?: string; children?: ReactNode }) {
  if (speaks(href)) return <span>{children}</span>;
  if (!OUTSIDE.test(href)) return <span className="text-primary underline">{children}</span>;
  return (
    <WithPlace href={href} words={textOf(children)}>
      <span className="text-primary underline">
        {children}
        <Leaves />
      </span>
    </WithPlace>
  );
}

/** The line below a picture in an answer: the site it is from, as a link in the text. */
export const PictureSource = ({ href, label, children }: { href: string; label: string; children: string }) => (
  <Outside href={href} label={label} className="underline hover:text-foreground">
    {children}
    <Leaves />
  </Outside>
);

/** What an answer draws in place of a fenced block that names it, such as `chart`; `null`: it is only text after all. */
export type Fences = Readonly<Record<string, (props: { text: string; state: ProseState }) => ReactNode>>;

/** How an answer of a Heinzel is drawn in each state: as Markdown, with its links' places, its lists and its `fences`. */
export function answerComponents(
  fences: Fences,
  item: Components["li"],
  image: (state: ProseState) => Components["img"],
): Record<ProseState, Components> {
  const block =
    (state: ProseState): Components["pre"] =>
    (props) => {
      const Drawn = fences[languageOf(props.children)];
      const Fenced = fenced(state) as (props: ComponentProps<"pre">) => ReactNode;
      return Drawn ? <Drawn text={textOf(props.children)} state={state} /> : Fenced(props);
    };
  return {
    whole: { ...components, a: AnswerLink, li: item, img: image("whole"), pre: block("whole") },
    writing: { ...growing, a: AnswerLinkToBe, li: item, img: image("writing"), pre: block("writing") },
    cut: { ...cut, a: AnswerLink, li: item, img: image("cut"), pre: block("cut") },
  };
}

type MarkdownNode = {
  type: string;
  value?: string;
  children?: MarkdownNode[];
  position?: { start: { offset?: number }; end: { offset?: number } };
  data?: { hProperties?: Record<string, string> };
};
const LAST_LINE = /\n[ \t>]*(?:`{3,}|~{3,})[ \t]*$/;
/** Marks each fenced block whose last line is missing: one that is being written, or was cut off. */
const openBlocks = () => (tree: MarkdownNode, file: { toString: () => string }) => {
  const visit = (node: MarkdownNode) => {
    const { position } = node;
    if (node.type === "code" && !LAST_LINE.test(String(file).slice(position?.start.offset, position?.end.offset)))
      node.data = { hProperties: { "data-open": "" } };
    node.children?.forEach(visit);
  };
  visit(tree);
};
/** A report is a letter: a new line in it is a new line, where Markdown alone would run "18:00 ..." and "20:00 ..."
 * together into one paragraph. */
const keepLines = () => (tree: MarkdownNode) => {
  const visit = (node: MarkdownNode) => {
    node.children = node.children?.flatMap((child) => {
      visit(child);
      if (child.type !== "text" || !child.value?.includes("\n")) return [child];
      return child.value
        .split("\n")
        .flatMap((value, at) => [...(at ? [{ type: "break" }] : []), ...(value ? [{ type: "text", value }] : [])]);
    });
  };
  visit(tree);
};
const PLUGINS = [remarkGfm];
const REPORT_PLUGINS = [remarkGfm, keepLines];

/** Every address as react-markdown takes it, and the one that names a picture hz keeps; nothing loads by it. */
const address = (url: string, name: string) =>
  name === "src" && url.startsWith("picture:f-") ? url : defaultUrlTransform(url);

/** How a text draws its links and pictures itself, on a card as well: a note, whose files hz has (@/notes/NoteFiles). */
export type OwnParts = Readonly<Required<Pick<Components, "a" | "img">>>;
const SMALL_WITH_PICTURES = [...SMALL, "img"];

type PieceProps = { children: string; onCard: boolean; grows: boolean; drawn: Components; own?: OwnParts };
/** One stretch of the text, read once: what was written before the newest words is not read again with them. */
const Piece = memo(({ children, onCard, grows, drawn, own }: PieceProps) => (
  <Markdown
    remarkPlugins={[...(onCard ? REPORT_PLUGINS : PLUGINS), ...(grows ? [openBlocks] : [])]}
    components={own ? { ...drawn, ...own } : drawn}
    urlTransform={address}
    allowedElements={onCard ? (own ? SMALL_WITH_PICTURES : SMALL) : undefined}
    unwrapDisallowed={onCard}
    skipHtml
  >
    {children}
  </Markdown>
));

/**
 * `text` as Markdown. One that is still being written renders as far as it goes, and nothing in it can be pressed; no
 * command of one that was cut off can be run. The same text is not read again when what stands around it changes.
 * `small` is for a Heinzel's report, on a card or in its chat: no pictures, not even their links, no code block with
 * buttons, no link into hz, beside every other link the place it leads to, and its lines stay lines.
 * `drawn`: how an answer in the chat is drawn (`answerComponents`). `own`: links and pictures the text draws itself.
 */
export const Prose = memo(function Prose({
  children,
  className,
  small: onCard = false,
  state = "whole",
  drawn = IN_STATE,
  own,
}: {
  children: string;
  className?: string;
  small?: boolean;
  state?: ProseState;
  drawn?: Record<ProseState, Components>;
  own?: OwnParts;
}) {
  const texts = state === "writing" ? pieces(growingText(children)) : [children];
  return (
    <div className={cn(STYLE, onCard && "[&>:first-child]:mt-0 [&>:last-child]:mb-0", className)}>
      {texts.map((text, at) => (
        // biome-ignore lint/suspicious/noArrayIndexKey: a stretch is its place in the text, and only the last one grows
        <Piece key={at} onCard={onCard} grows={state !== "whole"} drawn={onCard ? small : drawn[state]} own={own}>
          {text}
        </Piece>
      ))}
    </div>
  );
});
