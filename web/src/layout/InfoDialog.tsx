// What's new and help inside the app, as dialogs over the screen (`?panel=changelog|help`), not pages on GitHub.
import { ListTree, X } from "lucide-react";
import { useEffect, useId, useRef, useState } from "react";
import type { SchemaPlainNotes } from "@/api/client";
import { useChangelog, useExpert, useNews } from "@/api/queries";
import { CopyCommand, Loaded } from "@/components/common";
import { PaneAction, PaneActions } from "@/components/PaneActions";
import { Prose } from "@/components/Prose";
import { ordinal, shownVersion, t } from "@/i18n";
import { usePaneFocus } from "@/lib/paneFocus";
import { releaseTime } from "@/lib/releaseTime";
import { cn } from "@/lib/utils";

export type Panel = "changelog" | "help";

export function InfoDialog({ panel, onClose }: { panel: Panel; onClose: () => void }) {
  const titleId = useId();
  const box = useRef<HTMLDivElement>(null);
  usePaneFocus({ open: true, pane: box, onClose });
  return (
    // biome-ignore lint/a11y/noStaticElementInteractions: a click on the backdrop closes it; Escape and the close button do for keyboards
    <div
      className="viewport-overlay fixed z-(--layer-modal) flex items-center justify-center bg-black/50 p-4"
      onMouseDown={onClose}
    >
      <div
        ref={box}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        onMouseDown={(event) => event.stopPropagation()}
        className="flex h-[min(48rem,100%)] w-[min(48rem,100%)] flex-col overflow-hidden rounded-xl border border-border bg-popover shadow-2xl"
      >
        <header className="flex h-12 shrink-0 items-center border-b border-border pr-2 pl-5">
          <h2 id={titleId} className="text-ui font-medium">
            {panel === "changelog" ? t("changelog.title") : t("account.help")}
          </h2>
          <div data-pane-chrome="" className="ml-auto">
            <PaneAction ghost icon={X} onClick={onClose} autoFocus>
              {t("settings.close")}
            </PaneAction>
          </div>
        </header>
        <div className="min-h-0 flex-1 overflow-y-auto px-6 pt-4 pb-10">
          {panel === "changelog" ? <Changelog /> : <Help />}
        </div>
      </div>
    </div>
  );
}

/** Of a test version `X.Y.ZrcN` what it is, in one line; null for every other version. */
export function testVersionLine(version: string): string | null {
  const [, next, count] = /^(\d+\.\d+\.\d+)rc(\d+)$/.exec(version) ?? [];
  return next && count ? t("changelog.test", { version, nth: ordinal(Number(count)), next }) : null;
}

/** What one version brings: its number, its day and its sentences. */
function Version({ notes }: Readonly<{ notes: SchemaPlainNotes }>) {
  const day = releaseTime(null, notes.day);
  return (
    <section className="mb-5">
      <h3 className="font-medium">
        {shownVersion(notes.version)} {day && <span className="text-sm font-normal text-muted-foreground">{day}</span>}
      </h3>
      <Sentences lines={notes.sentences ?? []} />
    </section>
  );
}

/** The sentences as the pull requests gave them, or that there is none. */
export function Sentences({ lines }: Readonly<{ lines: readonly string[] }>) {
  if (lines.length === 0) return <p className="mt-1 text-muted-foreground">{t("changelog.nothing")}</p>;
  return (
    <ul className="mt-1 list-disc space-y-1 pl-5">
      {lines.map((line) => (
        <li key={line}>{line}</li>
      ))}
    </ul>
  );
}

function Changelog() {
  const [newer, setNewer] = useState(false);
  const [everything, setEverything] = useState(false);
  const news = useNews(newer);
  const tab = (active: boolean) =>
    cn(
      "rounded-lg px-3 py-1.5 text-sm transition-colors hover:bg-accent/70",
      active ? "bg-accent text-foreground" : "text-muted-foreground",
    );
  const show = (next: boolean) => {
    setNewer(next);
    setEverything(false);
  };
  return (
    <>
      <div role="tablist" className="mb-4 flex gap-1">
        <button type="button" role="tab" aria-selected={!newer} className={tab(!newer)} onClick={() => show(false)}>
          {t("changelog.installed")}
        </button>
        <button type="button" role="tab" aria-selected={newer} className={tab(newer)} onClick={() => show(true)}>
          {t("changelog.newer")}
        </button>
      </div>
      <Loaded query={news}>
        {(versions) => {
          const [first] = versions;
          if (!first) return <p className="text-sm text-muted-foreground">{t("changelog.upToDate")}</p>;
          const test = testVersionLine(first.version);
          return (
            <>
              {test && <p className="mb-4 text-sm text-muted-foreground">{test}</p>}
              {versions.map((notes) => (
                <Version key={notes.version} notes={notes} />
              ))}
              {everything ? (
                <Everything newer={newer} />
              ) : (
                <PaneActions>
                  <PaneAction icon={ListTree} onClick={() => setEverything(true)}>
                    {t("changelog.everything")}
                  </PaneAction>
                </PaneActions>
              )}
            </>
          );
        }}
      </Loaded>
    </>
  );
}

/** Every change with its links, as the release tools write it: hundreds of thousands of characters, so only on demand. */
function Everything({ newer }: Readonly<{ newer: boolean }>) {
  const changelog = useChangelog(newer);
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => heading.current?.focus(), []); // the button that opened it is gone
  return (
    <div className="mt-6 border-t border-border pt-4">
      <h3 ref={heading} tabIndex={-1} className="mb-3 text-ui font-medium outline-none">
        {t("changelog.everything")}
      </h3>
      <Loaded query={changelog}>
        {(data) =>
          typeof data === "string" ? (
            <Prose>{data}</Prose>
          ) : (
            <>
              {data.map((release) => (
                <section key={release.version} className="mb-6">
                  <h4 className="text-lg font-semibold">
                    {shownVersion(release.version)}{" "}
                    <span className="text-sm font-normal text-muted-foreground">
                      {releaseTime(release.published_at, release.date)}
                    </span>
                  </h4>
                  <Prose>{release.notes}</Prose>
                </section>
              ))}
              <CopyCommand command="hz system update" />
            </>
          )
        }
      </Loaded>
    </div>
  );
}

/** `system.doctor:doctor` → `hz system doctor`; `org:show` → `hz org show`. */
export function commandOf(module: string, operation: string): string {
  const words = module.split(".");
  if (words.at(-1) !== operation) words.push(operation);
  return `hz ${words.join(" ")}`;
}

function Help() {
  const expert = useExpert();
  return (
    <>
      <Prose>{t("help.intro")}</Prose>
      <h3 className="mt-6 mb-2 text-ui font-medium">{t("help.commands")}</h3>
      <p className="mb-3 text-sm text-muted-foreground">{t("help.commandsIntro")}</p>
      <Loaded query={expert}>
        {(mode) => (
          <ul className="flex flex-col gap-2">
            {mode.operations
              .filter((item) => mode.expert || item.audience === "everyday")
              .map((item) => (
                <li key={`${item.module}:${item.operation}`}>
                  <CopyCommand command={commandOf(item.module, item.operation)} />
                </li>
              ))}
          </ul>
        )}
      </Loaded>
      <h3 className="mt-6 mb-2 text-ui font-medium">{t("help.stuck")}</h3>
      <Prose>{t("help.stuckBody")}</Prose>
    </>
  );
}
