// What a Heinzel could do by itself, to press: at the first start, and inside a Heinzel that does nothing yet. A press
// is the order, done at once; its row stands there afterwards with an Undo.
import { Button } from "@/components/ui/button";
import type { Example } from "./examples";

export function ExampleList({
  examples,
  labelledBy,
  busy,
  onPick,
}: Readonly<{ examples: readonly Example[]; labelledBy: string; busy: boolean; onPick: (one: Example) => void }>) {
  return (
    <ul aria-labelledby={labelledBy} className="flex flex-wrap gap-2">
      {examples.map((one) => (
        <li key={one.says}>
          <Button
            type="button"
            disabled={busy}
            className="h-auto min-h-11 rounded-2xl px-3 py-2 text-left font-normal whitespace-normal"
            onClick={() => onPick(one)}
          >
            {one.says}
          </Button>
        </li>
      ))}
    </ul>
  );
}
