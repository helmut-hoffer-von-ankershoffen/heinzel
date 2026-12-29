// Speaking instead of typing (ADR 0230): press, speak, press again, and the words stand in the field at the caret.
import { type RefObject, useCallback, useEffect, useRef, useState } from "react";
import { flushSync } from "react-dom";
import { ApiError } from "@/api/client";
import { registerReloadHold } from "@/features/runtime/updates/work";
import { t } from "@/i18n";
import { insertAt } from "./insert";
import { canRecord, forHz, type Recording, record } from "./record";
import { getLanguage, type Hearing, hear, hearing, type Language, stopGetting, whenForgotten } from "./server";

export type VoiceState =
  | { at: "ready" }
  /** The browser asks whether this page may listen. */
  | { at: "asking" }
  | { at: "listening"; since: number; level: () => number }
  | { at: "working" }
  /** The person's language is not on the Mac. `words`: what came out in the other one. */
  | { at: "missing"; language: Language; words?: string }
  /** The Mac has none of them. The person's own comes first. */
  | { at: "none"; offers: Language[] }
  /** The words are in the field, though they were perhaps said in a language the person went on without. */
  | { at: "hint"; language: Language }
  | { at: "getting"; language: Language; part: number }
  | { at: "got"; language: Language }
  /** `get`: the language that could not be had. `words`: what came out in the other one. */
  | { at: "failed"; why: string; get?: Language; words?: string | undefined };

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
  /** The same once more: the language, the recording if there is one, else a new one. */
  again: () => void;
  /** The language to speak while the missing one is not there. */
  other: Language | undefined;
  /** Get a missing language from Apple. */
  get: (language: Language) => void;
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
  /** The words that came of it in the other language, while the person's own is on its way. */
  const uncertain = useRef<string | undefined>(undefined);
  /** Counts what makes the answer to "Get" old news: Stop, or a recording. */
  const moved = useRef(0);
  /** The download hz has spoken of since "Get": an answer without it then means hz started anew. */
  const told = useRef<Language | null>(null);
  const take = useCallback((answer: Hearing) => {
    if (answer.getting) told.current = answer.getting.language;
    setMac(answer);
  }, []);
  const write = useRef(onValue);
  write.current = onValue;
  const active = state.at === "asking" || state.at === "listening" || state.at === "working";

  const discard = useCallback(() => {
    moved.current += 1;
    running.current?.abort();
    running.current = null;
    recording.current?.discard();
    recording.current = null;
    kept.current = null;
    uncertain.current = undefined;
    setState({ at: "ready" });
  }, []);
  // A recording belongs to the chat it was made in, and ends with it.
  // biome-ignore lint/correctness/useExhaustiveDependencies: another chat is another recording
  useEffect(() => discard, [sessionId, discard]);
  useEffect(() => (active ? registerReloadHold(() => true) : undefined), [active]);
  useEffect(() => registerReloadHold(() => kept.current !== null), []);

  useEffect(() => {
    if (!canRecord()) return;
    let latest = 0;
    const ask = (afresh: boolean) => {
      latest += 1;
      const mine = latest;
      hearing(afresh).then(
        (answer) => {
          if (mine !== latest || answer.unsure) return; // hz could not look: what was known holds
          take(answer);
          if (!answer.ready) discard(); // switched off: nothing listens on, and nothing waits unseen
        },
        () => {}, // no answer, no microphone
      );
    };
    // The switch may have been pressed in another window or on another device.
    const back = () => ask(true);
    ask(false);
    window.addEventListener("focus", back);
    const off = whenForgotten(() => ask(false));
    return () => {
      latest = -1;
      off();
      window.removeEventListener("focus", back);
    };
  }, [discard, take]);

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
        if (words && perhaps && !later(perhaps)) {
          uncertain.current = words;
          return setState({ at: "missing", language: perhaps, words });
        }
        kept.current = null;
        if (words) {
          setState(perhaps ? { at: "hint", language: perhaps } : { at: "ready" });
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
    const language = wanted(mac.missing);
    if (!mac.languages.length)
      setState({
        at: "none",
        offers: [...mac.missing].sort((a, b) => Number(b === language) - Number(a === language)),
      });
    else if (language && !later(language)) setState({ at: "missing", language });
    else listen();
  }, [mac, listen]);

  const getting = state.at === "getting" ? state.language : null;
  const noGet = useCallback((language: Language) => {
    const why = t("voice.no.get", { language: t(`voice.${language}`) });
    setState({ at: "failed", why, get: language, words: uncertain.current });
  }, []);
  const get = useCallback(
    (language: Language) => {
      setState({ at: "getting", language, part: 0 });
      told.current = null;
      const mine = moved.current;
      getLanguage(language).then(
        (answer) => mine === moved.current && take(answer),
        () => mine === moved.current && noGet(language),
      );
    },
    [noGet, take],
  );
  /** Without the language after all: what was said is offered as it came out, or there is nothing left to do. */
  const without = useCallback(
    (language: Language) => {
      if (uncertain.current === undefined) discard();
      else setState({ at: "missing", language, words: uncertain.current });
    },
    [discard],
  );
  const stopGet = useCallback(() => {
    if (!getting) return;
    moved.current += 1;
    told.current = null;
    without(getting);
    // What hz said before is of a download that is over now.
    setMac((now) => now && { ...now, getting: null });
    void stopGetting().then(
      (answer) => answer.unsure || take(answer),
      () => {},
    );
  }, [getting, without, take]);

  const hearKept = useCallback(() => {
    const sound = kept.current;
    if (sound === null) return listen();
    const run = new AbortController();
    running.current = run;
    void toWords(run, async () => sound);
  }, [listen, toWords]);
  const failed = state.at === "failed" ? state.get : undefined;
  const again = useCallback(() => (failed ? get(failed) : hearKept()), [failed, get, hearKept]);
  const goOn = useCallback(() => {
    if (state.at !== "missing" && state.at !== "failed") return;
    if (state.at === "missing") later(state.language, true);
    if (state.words === undefined) return listen();
    discard();
    setLanded(true);
    land(state.words);
  }, [state, listen, discard, land]);
  useEffect(() => {
    if (!getting) return;
    let here = true;
    const timer = setInterval(() => {
      const under = told.current === getting; // as it was when asked: an older answer can't know of it
      void hearing(true).then(
        (answer) => {
          if (!here || answer.unsure) return;
          take(answer);
          const now = answer.getting;
          const lost = !now && under;
          if (!lost && (!now || now.language !== getting)) return;
          if (now && !now.over) return setState({ at: "getting", language: getting, part: now.part });
          here = false;
          if (now?.problem === "stopped") without(getting);
          else if (now ? now.problem : !answer.languages.includes(getting)) noGet(getting);
          else if (kept.current !== null) hearKept();
          else setState({ at: "got", language: getting });
        },
        () => {}, // hz is away for a moment: ask again
      );
    }, ASK_MS);
    return () => {
      here = false;
      clearInterval(timer);
    };
  }, [getting, take, hearKept, without, noGet]);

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
