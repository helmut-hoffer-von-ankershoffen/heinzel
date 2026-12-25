// Meet your first Heinzelmännchen (ADR 0157, canvas boards 17, 17b and 18): a name, the figure with its look
// editor (click a part, or use the list "Everything you can change"), Surprise me with Undo, and what it is there for.
// Used by the chat's first start and by the onboarding step 7: one first start, not two.
// The request id is kept until hz confirms, so a lost answer recovers the same Heinzel instead of making a second.
import { useQueryClient } from "@tanstack/react-query";
import { Shuffle, Undo2 } from "lucide-react";
import { type FormEvent, useId, useRef, useState } from "react";
import { api, problem, unwrap } from "@/api/client";
import { Button } from "@/components/ui/button";
import { MAX_ROLE } from "@/heinzel/jobs/RoleLine";
import { LookFigure, LookParts, type PartId } from "@/heinzel/LookEditor";
import { MISSIONS } from "@/heinzel/missions";
import { type Meeting, START_LOOK, SUGGESTED_NAMES, surprise } from "@/heinzel/surprise";
import { t } from "@/i18n";
import { isDurableSession, useComposerFocus } from "@/lib/chatIntent";
import { rememberHeinzel } from "./defaultHeinzel";

const REQUEST = "hz.chat.first-heinzel";

/** The request id for this name and look: kept until hz confirms, so a retry recovers the same Heinzel. */
function requestId(key: string): string {
  try {
    const stored: unknown = JSON.parse(localStorage.getItem(REQUEST) ?? "null");
    if (stored && typeof stored === "object" && "id" in stored && "name" in stored && typeof stored.id === "string") {
      if (stored.name === key) return stored.id;
    }
    const fresh = crypto.randomUUID();
    localStorage.setItem(REQUEST, JSON.stringify({ id: fresh, name: key }));
    return fresh;
  } catch {
    return crypto.randomUUID();
  }
}

/** Forget the first-start request: hz confirmed it, or the list already shows a Heinzel. */
export function settleFirstHeinzel() {
  try {
    localStorage.removeItem(REQUEST);
  } catch {
    // Nothing to forget without storage.
  }
}

export function MeetHeinzel({ onCreated }: { onCreated: (sessionId: string) => void }) {
  const client = useQueryClient();
  const [meeting, setMeeting] = useState<Meeting>({
    name: SUGGESTED_NAMES[0],
    suggested: SUGGESTED_NAMES[0],
    look: START_LOOK,
  });
  const [earlier, setEarlier] = useState<Meeting[]>([]);
  const [part, setPart] = useState<PartId>("hat");
  const [role, setRole] = useState("");
  // Made, but hz did not save what it is there for: only that is tried again, never a second Heinzel.
  const [made, setMade] = useState<string | null>(null);
  const [announce, setAnnounce] = useState("");
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);
  const creating = useRef(false);
  const field = useId();
  const nameInput = useRef<HTMLInputElement>(null);
  useComposerFocus(nameInput, true);
  const purpose = useId();
  const { name, look } = meeting;
  const shown = name.trim() || meeting.suggested;
  // Every change of the look or the name is one step back; typing a name is one step per burst, not per letter.
  const change = (next: Meeting) => {
    setEarlier((steps) => [...steps, meeting]);
    setMeeting(next);
  };
  const rollAgain = () => {
    const next = surprise(meeting);
    change(next);
    setAnnounce(t("meet.surprised", { name: next.name.trim() || next.suggested }));
  };
  const undo = () => {
    const previous = earlier[earlier.length - 1];
    if (!previous) return;
    setEarlier((steps) => steps.slice(0, -1));
    // The look goes back; the name only while it is still the suggestion, so Undo never eats what you typed.
    const untouched = name === meeting.suggested;
    setMeeting(untouched ? previous : { ...meeting, look: previous.look });
    setAnnounce("");
  };
  /** The list shows it only now: what it is there for is saved, or the person goes on without. */
  const finish = async (sessionId: string) => {
    await client.invalidateQueries({ queryKey: ["heinzel", "sessions"] });
    onCreated(sessionId);
  };
  const saveRole = async (sessionId: string): Promise<boolean> => {
    if (!role.trim()) return true;
    try {
      await unwrap(api.POST("/heinzel/set-role", { body: { session_id: sessionId, role: role.trim() } }));
      return true;
    } catch {
      return false;
    }
  };
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (creating.current) return;
    creating.current = true;
    setBusy(true);
    setFailed(false);
    try {
      if (made) {
        if (await saveRole(made)) await finish(made);
        else setFailed(true);
        return;
      }
      const { data, error, response } = await api.POST("/heinzel/new-chat", {
        body: { request_id: requestId(`${shown}|${JSON.stringify(look)}`), name: shown, appearance: look },
      });
      if (!response.ok || !data) throw problem(response.status, error);
      if (!isDurableSession(data.session_id)) throw new Error("Invalid creation acknowledgement");
      settleFirstHeinzel();
      rememberHeinzel(data.session_id);
      client.setQueryData(["heinzel", "session", data.session_id], data);
      if (await saveRole(data.session_id)) await finish(data.session_id);
      else setMade(data.session_id);
    } catch {
      setFailed(true);
      // A lost answer may still have made the Heinzel: the panel opens it as soon as the list shows it.
      void client.invalidateQueries({ queryKey: ["heinzel", "sessions"] });
    } finally {
      creating.current = false;
      setBusy(false);
    }
  };
  const why = (
    <div className="flex flex-col gap-2">
      <label htmlFor={purpose} className="text-sm font-medium">
        {t("meet.mission")}
      </label>
      <textarea
        id={purpose}
        aria-describedby={`${purpose}-help`}
        value={role}
        maxLength={MAX_ROLE}
        rows={3}
        onChange={(event) => setRole(event.target.value)}
        className="rounded-lg border border-border bg-card p-3 text-sm"
      />
      <ul aria-label={t("meet.missionSuggestions")} className="flex flex-wrap gap-2">
        {MISSIONS.map((mission) => (
          <li key={mission}>
            <Button type="button" data-pane-action onClick={() => setRole(t(mission))}>
              {t(mission)}
            </Button>
          </li>
        ))}
      </ul>
      <p id={`${purpose}-help`} className="text-xs text-muted-foreground">
        {t("meet.missionHelp")}
      </p>
    </div>
  );
  if (made)
    return (
      <form onSubmit={(event) => void submit(event)} className="flex w-full max-w-2xl flex-col gap-4 text-left">
        <p role="alert" className="text-sm">
          {t("meet.missionFailed", { name: shown })}
        </p>
        {why}
        <div className="flex flex-wrap gap-2">
          <Button type="submit" variant="solid" disabled={busy} className="h-11">
            {t("meet.missionRetry")}
          </Button>
          <Button type="button" disabled={busy} className="h-11" onClick={() => void finish(made)}>
            {t("meet.missionSkip")}
          </Button>
        </div>
      </form>
    );
  return (
    <form
      onSubmit={(event) => void submit(event)}
      className="@container flex w-full max-w-2xl flex-col gap-5 text-left"
    >
      {/* The chat pane is narrow on every screen: the figure stands beside the choices only where both have room. */}
      <div className="flex flex-col items-center gap-4 @lg:flex-row @lg:items-start">
        <LookFigure name={shown} look={look} part={part} onPart={setPart} />
        <div className="flex w-full min-w-0 flex-1 flex-col gap-4">
          <div className="flex flex-col gap-1">
            <label htmlFor={field} className="text-sm font-medium">
              {t("oneChat.nameLabel")}
            </label>
            <input
              id={field}
              ref={nameInput}
              value={name}
              maxLength={100}
              autoComplete="off"
              onChange={(event) => setMeeting({ ...meeting, name: event.target.value })}
              className="h-11 rounded-lg border border-border bg-card px-3"
            />
            <p className="text-xs text-muted-foreground">{t("meet.nameHelp")}</p>
          </div>
          <div className="flex flex-wrap gap-2">
            <Button type="button" variant="outline" className="min-h-11" onClick={rollAgain}>
              <Shuffle aria-hidden />
              {t("meet.surprise")}
            </Button>
            <Button type="button" variant="ghost" className="min-h-11" disabled={earlier.length === 0} onClick={undo}>
              <Undo2 aria-hidden />
              {t("meet.undo")}
            </Button>
          </div>
          <p role="status" className="sr-only">
            {announce}
          </p>
          <LookParts look={look} part={part} onPart={setPart} onLook={(next) => change({ ...meeting, look: next })} />
        </div>
      </div>
      {why}
      <Button type="submit" variant="solid" disabled={busy} className="h-11 self-start">
        {t("oneChat.start")}
      </Button>
      {failed && (
        <p role="alert" className="text-sm">
          {t("oneChat.createError")}
        </p>
      )}
      <p className="text-sm text-muted-foreground">{t("oneChat.later")}</p>
    </form>
  );
}
