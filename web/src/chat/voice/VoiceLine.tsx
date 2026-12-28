// The line above the words while somebody speaks: that it listens, how loud, how long, and the way out.
import { LoaderCircle, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import type { Voice } from "./useVoice";

const BARS = ["a", "b", "c", "d", "e", "f", "g"];
/** The last seconds are counted down. */
const LAST = 10;

function Level({ of }: { of: () => number }) {
  const bars = useRef<HTMLSpanElement>(null);
  useEffect(() => {
    const heard = BARS.map(() => 0);
    const draw = () => {
      heard.push(of());
      heard.shift();
      for (const [at, bar] of [...(bars.current?.children ?? [])].entries())
        (bar as HTMLElement).style.transform = `scaleY(${Math.max(0.12, heard[at] ?? 0)})`;
    };
    const timer = setInterval(draw, 80);
    return () => clearInterval(timer);
  }, [of]);
  return (
    <span ref={bars} data-voice-level="" aria-hidden="true" className="flex h-6 shrink-0 items-center gap-0.5">
      {BARS.map((bar) => (
        <span key={bar} className="h-full w-1 rounded-full bg-foreground" style={{ transform: "scaleY(0.12)" }} />
      ))}
    </span>
  );
}

function Time({ since, most }: { since: number; most: number }) {
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 250);
    return () => clearInterval(timer);
  }, []);
  const seconds = Math.min(most, Math.max(0, Math.floor((now - since) / 1000)));
  const left = most - seconds;
  return (
    <span role="timer" className="text-muted-foreground tabular-nums">
      {left <= LAST
        ? t("voice.left", { seconds: left })
        : `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`}
    </span>
  );
}

/** A language this Mac lacks: whether to get it, how far it is, and that it is here. */
function LanguageLine({ voice }: { voice: Voice }) {
  const { state, other } = voice;
  if (state.at === "none")
    return (
      <div data-voice="none" className="space-y-1 px-3.5 pt-2.5 text-sm">
        <p role="alert">{t("voice.none")}</p>
        <p className="text-muted-foreground text-xs">{t("voice.about")}</p>
        <div className="flex flex-wrap gap-1.5 pt-1">
          {state.offers.map((language) => (
            <Button key={language} type="button" variant="outline" className="h-11" onClick={() => voice.get(language)}>
              {t("voice.get", { language: t(`voice.${language}`) })}
            </Button>
          ))}
          <Button type="button" variant="ghost" className="h-11" onClick={voice.discard}>
            {t("voice.close")}
          </Button>
        </div>
      </div>
    );
  if (state.at === "hint") {
    const language = t(`voice.${state.language}`);
    return (
      <div data-voice="hint" className="flex flex-wrap items-center gap-x-1 pt-1.5 pr-1.5 pl-3.5 text-sm">
        <p className="min-w-0 flex-1 basis-40 text-muted-foreground">{t("voice.hint", { language })}</p>
        <Button type="button" variant="ghost" className="h-11 px-2.5" onClick={() => voice.get(state.language)}>
          {t("voice.get", { language })}
        </Button>
        <Button type="button" variant="ghost" className="h-11 px-2.5" onClick={voice.discard}>
          {t("voice.close")}
        </Button>
      </div>
    );
  }
  if (state.at !== "missing" && state.at !== "getting" && state.at !== "got") return null;
  const language = t(`voice.${state.language}`);
  if (state.at === "missing")
    return (
      <div data-voice="missing" className="space-y-1 px-3.5 pt-2.5 text-sm">
        <p role="alert">{t(state.words === undefined ? "voice.missing" : "voice.perhaps", { language })}</p>
        <p className="text-muted-foreground text-xs">{t("voice.about")}</p>
        <div className="flex flex-wrap gap-1.5 pt-1">
          <Button type="button" variant="outline" className="h-11" onClick={() => voice.get(state.language)}>
            {t("voice.get", { language })}
          </Button>
          {(state.words !== undefined || other) && (
            <Button type="button" variant="ghost" className="h-11" onClick={voice.goOn}>
              {state.words === undefined
                ? t("voice.goOn", { language: t(`voice.${other ?? "en"}`) })
                : t("voice.useIt")}
            </Button>
          )}
          <Button type="button" variant="ghost" className="h-11" onClick={voice.discard}>
            {t("voice.close")}
          </Button>
        </div>
      </div>
    );
  const part = state.at === "getting" ? Math.round(state.part * 100) : 100;
  return (
    <div data-voice={state.at} className="flex items-center gap-2.5 pt-1.5 pr-1.5 pl-3.5 text-sm">
      <p role="status" className="min-w-0 flex-1">
        {t(state.at === "got" ? "voice.got" : "voice.getting", { language })}
      </p>
      {state.at === "getting" && (
        <>
          <progress max={100} value={part} aria-label={t("voice.getting", { language })} className="w-16 shrink-0" />
          <span className="shrink-0 text-muted-foreground tabular-nums">{t("voice.part", { part })}</span>
        </>
      )}
      <Button
        type="button"
        variant="ghost"
        className="h-11 shrink-0 px-2.5"
        onClick={state.at === "getting" ? voice.stopGet : voice.discard}
      >
        {t(state.at === "getting" ? "voice.stop" : "voice.close")}
      </Button>
    </div>
  );
}

export function VoiceLine({ voice }: { voice: Voice }) {
  const { state } = voice;
  const heard =
    state.at === "listening"
      ? t("voice.listening")
      : state.at === "working"
        ? t("voice.working")
        : voice.landed && state.at === "ready"
          ? t("voice.here")
          : voice.landed && state.at === "hint"
            ? `${t("voice.here")} ${t("voice.hint", { language: t(`voice.${state.language}`) })}`
            : "";
  return (
    <>
      <p role="status" className="sr-only">
        {heard}
      </p>
      {state.at === "failed" ? (
        <div data-voice="failed" className="flex flex-wrap items-center gap-x-2 px-3.5 pt-1.5 text-sm">
          <p role="alert" className="min-w-0 flex-1 basis-48 break-words">
            {t("voice.failed")} {state.why}
          </p>
          <Button type="button" variant="outline" className="h-11" onClick={voice.again}>
            {t("voice.again")}
          </Button>
          {state.words !== undefined && (
            <Button type="button" variant="ghost" className="h-11" onClick={voice.goOn}>
              {t("voice.useIt")}
            </Button>
          )}
          <Button type="button" variant="ghost" className="h-11" onClick={voice.discard}>
            {t("voice.close")}
          </Button>
        </div>
      ) : voice.active ? (
        <div data-voice={state.at} className="flex items-center gap-2.5 pt-1.5 pr-1.5 pl-3.5 text-sm">
          {state.at === "listening" ? (
            <Level of={state.level} />
          ) : (
            <LoaderCircle aria-hidden="true" className="size-5 shrink-0 motion-safe:animate-spin" />
          )}
          <span className="min-w-0 truncate">
            {t(state.at === "asking" ? "voice.allow" : state.at === "listening" ? "voice.listening" : "voice.working")}
          </span>
          {state.at === "listening" && <Time since={state.since} most={voice.mostSeconds} />}
          <Button
            type="button"
            variant="ghost"
            className="ml-auto h-11 shrink-0 gap-1.5 px-2.5"
            onClick={voice.discard}
          >
            <X aria-hidden="true" />
            {t("voice.discard")}
          </Button>
        </div>
      ) : (
        <LanguageLine voice={voice} />
      )}
    </>
  );
}
