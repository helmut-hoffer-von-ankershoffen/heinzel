// What a person ticked off in a list of an answer, kept on this device: a shopping list is ticked where it is carried.
import { useState } from "react";

const KEY = "hz.answer.ticks";
/** The answers whose ticks are kept; the ones touched longest ago go first. */
const MOST = 40;
type Kept = Record<string, Record<string, boolean>>;

function kept(): Kept {
  try {
    const found = JSON.parse(localStorage.getItem(KEY) ?? "{}") as unknown;
    return found && typeof found === "object" && !Array.isArray(found) ? (found as Kept) : {};
  } catch {
    return {};
  }
}

/** Whether the entry `at` of the answer `message` is ticked, `written` until the person says otherwise. */
export function useTick(message: string, at: number, written: boolean): [boolean, () => void] {
  const [ticked, setTicked] = useState(() => kept()[message]?.[at] ?? written);
  const press = () => {
    const next = !ticked;
    setTicked(next);
    try {
      const { [message]: mine, ...others } = kept();
      const rest = Object.entries(others).slice(1 - MOST);
      localStorage.setItem(KEY, JSON.stringify({ ...Object.fromEntries(rest), [message]: { ...mine, [at]: next } }));
    } catch {
      // Nothing can be kept here: the tick lasts as long as the page.
    }
  };
  return [ticked, press];
}
