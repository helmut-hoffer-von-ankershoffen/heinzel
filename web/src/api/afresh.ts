// A read a person asked for just now (a pull at the page's top, "Refresh") wants a new answer, not one hz keeps for a
// moment. While such a round runs, every read says so, in a header of its own: `Cache-Control: no-cache` can't tell it,
// for a browser adds that to each read it keeps nothing of (`cache: "no-store"`), such as every poll of the calendar.

/** The name hz reads it under (`services/core/_afresh.py`). It is a wish: hz decides what it reads anew. */
export const AFRESH = "X-Heinzel-Afresh";

let rounds = 0;

/** What a read adds to its headers now: nothing outside a round. */
export const afresh = (): Record<string, string> => (rounds > 0 ? { [AFRESH]: "1" } : {});

/** From now on until the returned function is called, reads ask for new answers. */
export function askAfresh(): () => void {
  rounds += 1;
  let open = true;
  return () => {
    if (open) rounds -= 1;
    open = false;
  };
}
