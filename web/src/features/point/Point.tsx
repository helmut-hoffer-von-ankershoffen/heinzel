// The steps of "Suggest a change", loaded when it is first used: choose who gets it (only once), pick, write, send, and the notice at the end.
import { type QueryClient, useQueryClient } from "@tanstack/react-query";
import { useCallback } from "react";
import { api, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import { useSearchParams } from "@/lib/address";
import { Ask } from "./Ask";
import { withMarks } from "./Markup";
import { nameOf, pageName, sortOf } from "./names";
import { Picker } from "./Picker";
import { packed, takePicture, windowSize } from "./picture";
import { Sent } from "./Sent";
import { closeSheet, Sheet } from "./Sheet";
import { changeDraft, type Draft, type Goes, goOnPointing, point, setPoint, usePoint } from "./store";
import { titleOf } from "./title";

/** The element is chosen: open the sheet at once, and put the picture in when it is there. */
async function write(element: Element): Promise<void> {
  const before = point().draft;
  const { width, height } = windowSize();
  const draft: Draft = {
    text: before?.text ?? "",
    kind: before?.kind ?? "wish",
    place: {
      page: pageName(),
      element: nameOf(element),
      sort: sortOf(element),
      window: `${width} x ${height}`,
      theme: document.documentElement.classList.contains("dark") ? "dark" : "light",
    },
    picture: "taking",
    bare: false,
    marks: [],
    unanswered: before?.unanswered ?? false,
  };
  // The copy of the page is made before the sheet covers it; only drawing it takes a moment.
  const picture = takePicture(element);
  setPoint({ stage: "write", draft, error: null });
  const taken = await picture.catch(() => "failed" as const);
  const now = point().draft;
  if (now?.picture === "taking") setPoint({ draft: { ...now, picture: taken } });
}

/** Send says where the page said it goes: chosen otherwise meanwhile, nothing is sent and the page says the new place. */
async function send(queries: QueryClient, goes: Goes | undefined): Promise<void> {
  const { draft, sending } = point();
  if (!draft || sending) return;
  setPoint({ sending: true, error: null, draft: { ...draft, unanswered: true } });
  try {
    const { text, kind, place, picture, bare, marks } = draft;
    const { page, element, window, theme } = place;
    const taken = typeof picture === "object" && !bare ? await withMarks(picture, marks, packed) : null;
    const sent = await unwrap(
      api.POST("/suggest/send", {
        body: {
          text,
          title: titleOf(text) || null,
          kind,
          page,
          element,
          window,
          theme,
          picture: taken?.slice(taken.indexOf(",") + 1) ?? null,
          to_tracker: goes?.adapter,
          to_project: goes?.project,
        },
      }),
    );
    setPoint({ stage: "off", draft: null, sending: false, sent });
    void queries.invalidateQueries({ queryKey: keys.suggest.list });
    // An open page of the plugin that took it shows it at once, also behind "Open it".
    void queries.invalidateQueries({ queryKey: keys["view-data"].all });
  } catch (error) {
    // A network failure says nothing about whether the tracker got it: a second Send could file it twice.
    const answered = !(error instanceof TypeError);
    let said = answered ? (error as Error).message : null;
    if (answered) {
      changeDraft({ unanswered: false });
      // Before Send can be pressed again the page shows where it goes now, or why it goes nowhere.
      await queries.invalidateQueries({ queryKey: keys.suggest.ready });
      const now = queries.getQueryData<Goes>(keys.suggest.ready);
      if (now?.ready === false && now.reason) said = now.reason;
    }
    setPoint({ stage: "write", sending: false, error: said });
  }
}

export default function Point() {
  const { stage, draft, sending, error, sent } = usePoint();
  const queries = useQueryClient();
  const [, setParams] = useSearchParams();
  const choose = useCallback((element: Element) => void write(element), []);
  const end = useCallback(() => setPoint({ stage: point().draft?.text.trim() ? "write" : "off" }), []);
  const list = useCallback(() => {
    closeSheet();
    setParams((current) => {
      const next = new URLSearchParams(current);
      next.set("panel", "suggestions");
      return next;
    });
  }, [setParams]);
  return (
    <>
      {stage === "ask" && <Ask onReady={goOnPointing} onClose={closeSheet} />}
      {stage === "pick" && <Picker onChoose={choose} onEnd={end} onList={list} />}
      {stage === "write" && draft && (
        <Sheet
          draft={draft}
          sending={sending}
          error={error}
          onAgain={() => setPoint({ stage: "pick", error: null })}
          onClose={closeSheet}
          onSend={(goes) => void send(queries, goes)}
          onList={list}
        />
      )}
      {sent && <Sent issue={sent} />}
    </>
  );
}
