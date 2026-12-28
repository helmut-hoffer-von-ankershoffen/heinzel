// Speaking instead of typing (ADR 0230): press, speak, press again, and the words stand in the field at the caret.
import { type RefObject, useCallback, useEffect, useRef, useState } from "react";
import { flushSync } from "react-dom";
import { ApiError } from "@/api/client";
import { registerReloadHold } from "@/features/runtime/updates/work";
import { t } from "@/i18n";
import { insertAt } from "./insert";
import { canRecord, forHz, type Recording, record } from "./record";
import { getLanguage, type Hearing, hear, hearing, type Language, stopGetting } from "./server";

export type VoiceState =
  | { at: "ready" }
  /** The browser asks whether this page may listen. */
  | { at: "asking" }
  | { at: "listening"; since: number; level: () => number }
  | { at: "working" }
  /** The person's language is not on the Mac. `words`: what came out in the other one. */
  | { at: "missing"; language: Language; words?: string }
  | { at: "getting"; language: Language; part: number }
  | { at: "got"; language: Language }
  | { at: "failed"; why: string };

export type Voice = {
  /** Whether there is a microphone to show at all. */
  offered: boolean;
  state: VoiceState;
  /** From the press until the words are here or it failed. */
  active: boolean;
  /** The words of the last recording are in the field. */
  landed: boolean;
  mostSeconds: number;
  start: () => void;
  finish: () => void;
  /** Throw the recording away, or close what went wrong. */
  discard: () => void;
  /** The same recording once more if there is one, else a new one. */
  again: () => void;
  /** The language to speak while the missing one is not there. */
  other: Language | undefined;
  /** Get the missing language from Apple. */
  get: () => void;
  stopGet: () => void;
  /** Not now: speak the other language, or take the words as they are. */
  goOn: () => void;
};

const LATER = "hz.voice.later";
/** Somebody who said once that they go on without a language is not asked at every press. */
function later(language: Language, set = false): boolean {
  try {
    if (set) localStorage.setItem(LATER, language);
    return localStorage.getItem(LATER) === language;
  } catch {
    return set;
  }
}

/** The language this person reads in, of those the Mac lacks. */
const wanted = (missing: Language[]): Language | undefined => {
  const [first] = navigator.languages.map((one) => one.slice(0, 2)).filter((one) => one === "de" || one === "en");
  return missing.find((one) => one === first);
};

/** How often the page asks how much of a language has arrived. */
const ASK_MS = 1000;

/** Less than a third of a second, in base64. */
const SHORT = (16_000 * 2 * 0.3 * 4) / 3;

function whyNot(error: unknown): string {
  const name = error instanceof DOMException ? error.name : "";
  if (name === "NotAllowedError" || name === "SecurityError") return t("voice.no.allowed");
  if (name === "NotFoundError" || name === "OverconstrainedError") return t("voice.no.microphone");
  return t("voice.no.start");
}

export function useVoice({
  sessionId,
  input,
  onValue,
}: {
  sessionId: string;
  input: RefObject<HTMLTextAreaElement | null>;
  onValue: (value: string) => void;
}): Voice {
  const [mac, setMac] = useState<Hearing | null>(null);
  const mostSeconds = mac?.ready ? mac.most_seconds : 0;
  const [state, setState] = useState<VoiceState>({ at: "ready" });
  const [landed, setLanded] = useState(false);
  const running = useRef<AbortController | null>(null);
  const recording = useRef<Recording | null>(null);
  /** What hz has not turned into words yet: a failed call must not cost two minutes of speech. */
  const kept = useRef<string | null>(null);
  const write = useRef(onValue);
  write.current = onValue;
  const active = state.at === "asking" || state.at === "listening" || state.at === "working";

  useEffect(() => {
    if (!canRecord()) return;
    let here = true;
    hearing().then(
      (answer) => here && setMac(answer),
      () => {}, // no answer, no microphone
    );
    return () => {
      here = false;
    };
  }, []);

  const discard = useCallback(() => {
    running.current?.abort();
    running.current = null;
    recording.current?.discard();
    recording.current = null;
    kept.current = null;
    setState({ at: "ready" });
  }, []);
  // A recording belongs to the chat it was made in, and ends with it.
  // biome-ignore lint/correctness/useExhaustiveDependencies: another chat is another recording
  useEffect(() => discard, [sessionId, discard]);
  useEffect(() => (active ? registerReloadHold(() => true) : undefined), [active]);

  const land = useCallback(
    (words: string) => {
      const field = input.current;
      if (!field) return;
      const { text, caret } = insertAt(field.value, field.selectionEnd, words);
      flushSync(() => write.current(text));
      field.setSelectionRange(caret, caret);
      // On a phone the keyboard would come up over what one wants to read.
      if (!matchMedia("(pointer: coarse)").matches) field.focus({ preventScroll: true });
    },
    [input],
  );

  const toWords = useCallback(
    async (run: AbortController, sound: () => Promise<string>) => {
      setState({ at: "working" });
      let why = t("voice.no.sound");
      try {
        const ready = await sound();
        if (run.signal.aborted) return;
        kept.current = ready;
        why = t("voice.no.answer");
        // Pressed twice in a row: there is no word in that, and hz need not be asked.
        const { text: words, perhaps } = ready.length < SHORT ? { text: "" } : await hear(ready, run.signal);
        if (run.signal.aborted) return;
        // The recording stays: once the language is here, it becomes words after all.
        if (words && perhaps && !later(perhaps)) return setState({ at: "missing", language: perhaps, words });
        kept.current = null;
        if (words) {
          setState({ at: "ready" });
          setLanded(true);
          land(words);
        } else setState({ at: "failed", why: t("voice.no.words") });
      } catch (error) {
        if (run.signal.aborted) return;
        // hz says itself why it could not. The recording stays for another try until it is thrown away.
        setState({ at: "failed", why: error instanceof ApiError ? error.message : why });
      }
    },
    [land],
  );

  const finish = useCallback(() => {
    const [run, heard] = [running.current, recording.current];
    if (!run || !heard) return;
    recording.current = null;
    void toWords(run, async () => forHz(await heard.finish(), mostSeconds));
  }, [toWords, mostSeconds]);

  const listen = useCallback(() => {
    discard();
    setLanded(false);
    const run = new AbortController();
    running.current = run;
    setState({ at: "asking" });
    record(run.signal, () => finish()).then(
      (heard) => {
        if (run.signal.aborted) return heard.discard();
        recording.current = heard;
        setState({ at: "listening", since: Date.now(), level: heard.level });
      },
      (error: unknown) => {
        if (!run.signal.aborted) setState({ at: "failed", why: whyNot(error) });
      },
    );
  }, [discard, finish]);

  const start = useCallback(() => {
    if (!mac) return;
    if (mac.getting && !mac.getting.over)
      return setState({ at: "getting", language: mac.getting.language, part: mac.getting.part });
    const language = mac.languages.length ? wanted(mac.missing) : mac.missing[0];
    if (language && !(mac.languages.length && later(language))) setState({ at: "missing", language });
    else listen();
  }, [mac, listen]);

  const again = useCallback(() => {
    const sound = kept.current;
    if (sound === null) return listen();
    const run = new AbortController();
    running.current = run;
    void toWords(run, async () => sound);
  }, [listen, toWords]);

  const getting = state.at === "getting" ? state.language : null;
  const noGet = useCallback(
    (language: Language) => setState({ at: "failed", why: t("voice.no.get", { language: t(`voice.${language}`) }) }),
    [],
  );
  const get = useCallback(() => {
    if (state.at !== "missing") return;
    const { language } = state;
    setState({ at: "getting", language, part: 0 });
    getLanguage(language).then(setMac, () => noGet(language));
  }, [state, noGet]);
  const stopGet = useCallback(() => {
    discard();
    void stopGetting().then(setMac, () => {});
  }, [discard]);
  const goOn = useCallback(() => {
    if (state.at !== "missing") return;
    later(state.language, true);
    if (state.words === undefined) return listen();
    discard();
    setLanded(true);
    land(state.words);
  }, [state, listen, discard, land]);
  useEffect(() => {
    if (!getting) return;
    let here = true;
    const timer = setInterval(() => {
      void hearing(true).then(
        (answer) => {
          if (!here) return;
          setMac(answer);
          const now = answer.getting;
          if (!now || now.language !== getting) return;
          if (!now.over) return setState({ at: "getting", language: getting, part: now.part });
          here = false;
          if (now.problem === "stopped") discard();
          else if (now.problem) noGet(getting);
          else if (kept.current !== null) again();
          else setState({ at: "got", language: getting });
        },
        () => {}, // hz is away for a moment: ask again
      );
    }, ASK_MS);
    return () => {
      here = false;
      clearInterval(timer);
    };
  }, [getting, again, discard, noGet]);

  // Two minutes at most: what was said until then becomes words.
  const since = state.at === "listening" ? state.since : null;
  useEffect(() => {
    if (since === null) return;
    const timer = setTimeout(finish, since + mostSeconds * 1000 - Date.now());
    return () => clearTimeout(timer);
  }, [since, mostSeconds, finish]);

  useEffect(() => {
    if (!active) return;
    const onEscape = (event: KeyboardEvent) => {
      if (event.key !== "Escape" || event.isComposing) return;
      event.preventDefault();
      event.stopPropagation(); // the chat itself stays open
      discard();
      input.current?.focus({ preventScroll: true });
    };
    window.addEventListener("keydown", onEscape, true);
    return () => window.removeEventListener("keydown", onEscape, true);
  }, [active, discard, input]);

  return {
    ...{ offered: mostSeconds > 0, state, active, landed, mostSeconds, start, finish, discard, again },
    ...{ other: mac?.languages[0], get, stopGet, goOn },
  };
}
