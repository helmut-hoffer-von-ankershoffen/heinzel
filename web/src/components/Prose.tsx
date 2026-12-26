// Markdown as the app shows it, GitHub-flavoured (remark-gfm): headings, emphasis, strikethrough, inline and fenced
// code, quotes, nested and task lists, tables, rules, links and line breaks, in the theme's tokens. The chat's answers,
// the changelog and help all use it. No raw HTML is rendered; links go only to http(s), mailto or a screen of the app;
// images are not loaded (the CSP and your privacy), they show as a link with their alt text, as a terminal would. The
// one exception: a change-log screenshot this app ships itself under /changelog-media/ (same origin, `img-src 'self'`),
// with alt text, shown as a thumbnail that enlarges in a dialog.
import { Check, Copy, SquareTerminal, X } from "lucide-react";
import {
  type ComponentProps,
  isValidElement,
  type ReactNode,
  type RefObject,
  useLayoutEffect,
  useRef,
  useState,
} from "react";
import { createPortal } from "react-dom";
import Markdown, { type Components } from "react-markdown";
import { Link } from "react-router";
import remarkGfm from "remark-gfm";
import { runSuggested, suggestedAction } from "@/components/CommandActions";
import { PaneAction, PaneChrome } from "@/components/PaneActions";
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
function textOf(node: ReactNode): string {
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
type ProseState = "whole" | "writing" | "cut";

/**
 * A fenced code block: monospace, scrolling sideways, with Copy and, for a one-line shell command, a button. A model or
 * somebody outside wrote the text, so only a command known to only read runs at once; any other is put into the
 * terminal for the person to read and press Enter. One that may be half there never is: `rm -rf ~/old` is `rm -rf ~/`
 * while it is being written, and stays so in an answer that was cut off.
 */
export function CodeBlock({ code, language, state = "whole" }: { code: string; language: string; state?: ProseState }) {
  const [copied, setCopied] = useState(false);
  const command = code.trim().replace(/^\$ /, "");
  const line = SHELLS.has(language) && command !== "" && !command.includes("\n");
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
      <pre className="overflow-x-auto p-3 pr-20 font-mono text-ui-sm leading-relaxed">
        <code>{code.replace(/\n$/, "")}</code>
      </pre>
      {line && !label && state === "writing" && <div aria-hidden className="mb-1 h-8" /> /* the button's place */}
      {runnable && !label && (
        // In words, not only an icon: it doesn't run anything, the person does.
        <Button
          variant="ghost"
          size="sm"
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

const Outside = ({ href, children }: { href: string; children?: ReactNode }) => (
  <a href={href} target="_blank" rel="noreferrer noopener" className="text-primary underline">
    {children}
  </a>
);

/** The language a fenced code block names. */
function languageOf(children: ReactNode): string {
  const child = Array.isArray(children) ? children[0] : children;
  const className = isValidElement<{ className?: string }>(child) ? (child.props.className ?? "") : "";
  return /language-([\w-]+)/.exec(className)?.[1]?.toLowerCase() ?? "";
}

const components: Components = {
  a: ({ href = "", children }) =>
    speaks(href) ? (
      <span>{children}</span>
    ) : OUTSIDE.test(href) ? (
      <Outside href={href}>{children}</Outside>
    ) : href.startsWith("/") && !href.startsWith("//") ? (
      <Link to={href} className="text-primary underline">
        {children}
      </Link>
    ) : (
      <span>{children}</span>
    ),
  img: ({ src, alt }) => {
    if (typeof src === "string" && alt?.trim() && CHANGELOG_MEDIA.test(src))
      return <ChangelogShot src={src} alt={alt} />;
    const label = t("prose.image", { alt: alt || t("prose.untitled") });
    return typeof src === "string" && OUTSIDE.test(src) ? <Outside href={src}>{label}</Outside> : <span>{label}</span>;
  },
  pre: ({ children }) => <CodeBlock code={textOf(children)} language={languageOf(children)} />,
  table: ({ children }) => (
    <div className="my-2 max-w-full overflow-x-auto">
      <table className="border-collapse text-ui-sm">{children}</table>
    </div>
  ),
  input: (props: ComponentProps<"input">) => <input {...props} disabled className="mr-1.5 align-middle" />,
};

/** An answer that is still being written: a link or a command that is only half there looks as it will, and does nothing. */
const growing: Components = {
  ...components,
  a: ({ href = "", children }) => (
    <span className={speaks(href) ? undefined : "text-primary underline"}>{children}</span>
  ),
  img: ({ alt }) => <span>{t("prose.image", { alt: alt || t("prose.untitled") })}</span>,
  pre: ({ children }) => <CodeBlock state="writing" code={textOf(children)} language={languageOf(children)} />,
};

/** An answer that was cut off: its last command may be half of one, so none of them is run from here. */
const cut: Components = {
  ...components,
  pre: ({ children }) => <CodeBlock state="cut" code={textOf(children)} language={languageOf(children)} />,
};
const IN_STATE: Record<ProseState, Components> = { whole: components, writing: growing, cut };

const STYLE =
  "min-w-0 break-words leading-relaxed [&_blockquote]:my-2 [&_blockquote]:border-l-2 [&_blockquote]:border-border [&_blockquote]:pl-3 [&_blockquote]:text-muted-foreground [&_del]:text-muted-foreground [&_h1]:mt-3 [&_h1]:mb-2 [&_h1]:text-xl [&_h1]:font-semibold [&_h2]:mt-3 [&_h2]:mb-1.5 [&_h2]:text-lg [&_h2]:font-semibold [&_h3]:mt-2 [&_h3]:mb-1 [&_h3]:font-medium [&_h4]:font-medium [&_hr]:my-3 [&_hr]:border-border [&_li]:my-0.5 [&_ol]:list-decimal [&_ol]:pl-5 [&_p]:my-1.5 [&_strong]:font-semibold [&_td]:border [&_td]:border-border [&_td]:px-2 [&_td]:py-1 [&_th]:border [&_th]:border-border [&_th]:bg-muted [&_th]:px-2 [&_th]:py-1 [&_th]:text-left [&_ul]:list-disc [&_ul]:pl-5 [&_li>ul]:my-0 [&_li>ol]:my-0 [&_.contains-task-list]:list-none [&_.contains-task-list]:pl-1 [&_:not(pre)>code]:rounded [&_:not(pre)>code]:bg-muted [&_:not(pre)>code]:px-1 [&_:not(pre)>code]:font-mono [&_:not(pre)>code]:text-[0.9em]";

const Subheading = ({ children }: { children?: ReactNode }) => <p className="mt-3 font-semibold">{children}</p>;

/**
 * A link in a report that was written after a stranger's mail was read: it says where it leads, and it leads nowhere in
 * hz itself, only its words stay.
 */
function PlacedLink({ href = "", children }: { href?: string; children?: ReactNode }) {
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

/** For a text on a card: its headings are lines of the card, no outline of their own, and code is only text. */
const small: Components = {
  ...components,
  a: PlacedLink,
  ...Object.fromEntries(["h1", "h2", "h3", "h4", "h5", "h6"].map((name) => [name, Subheading])),
};
const SMALL =
  "a blockquote br code del em h1 h2 h3 h4 h5 h6 hr input li ol p strong table tbody td th thead tr ul".split(" ");

type MarkdownNode = { type: string; value?: string; children?: MarkdownNode[] };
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

/**
 * `text` as Markdown. One that is still being written renders as far as it goes, and nothing in it can be pressed; no
 * command of one that was cut off can be run.
 * `small` is for a Heinzel's report, on a card or in its chat: no pictures, not even their links, no code block with
 * buttons, no link into hz, beside every other link the place it leads to, and its lines stay lines.
 */
export function Prose({
  children,
  className,
  small: onCard = false,
  state = "whole",
}: {
  children: string;
  className?: string;
  small?: boolean;
  state?: ProseState;
}) {
  return (
    <div className={cn(STYLE, onCard && "[&>:first-child]:mt-0 [&>:last-child]:mb-0", className)}>
      <Markdown
        remarkPlugins={onCard ? REPORT_PLUGINS : PLUGINS}
        components={onCard ? small : IN_STATE[state]}
        allowedElements={onCard ? SMALL : undefined}
        unwrapDisallowed={onCard}
        skipHtml
      >
        {children}
      </Markdown>
    </div>
  );
}
