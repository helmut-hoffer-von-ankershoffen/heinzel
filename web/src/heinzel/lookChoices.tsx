// The choices of a look with their words, and its colours as swatches; the look editor shows them.
import { type CSSProperties, type KeyboardEvent, useId } from "react";
import type { AGES, BEARDS, BUILDS, Cloth, HATS } from "@/components/heinzel";
import { Button } from "@/components/ui/button";
import { type MessageKey, t } from "@/i18n";
import { cn } from "@/lib/utils";

export const AGE_LABEL: Record<(typeof AGES)[number], MessageKey> = {
  baby: "personal.age.baby",
  young: "personal.age.young",
  grown: "personal.age.grown",
  old: "personal.age.old",
};
export const BEARD_LABEL: Record<(typeof BEARDS)[number], MessageKey> = {
  none: "personal.beard.none",
  short: "personal.beard.short",
  medium: "personal.beard.medium",
  long: "personal.beard.long",
};
export const BUILD_LABEL: Record<(typeof BUILDS)[number], MessageKey> = {
  slim: "personal.build.slim",
  regular: "personal.build.regular",
  round: "personal.build.round",
};
const COLOUR_LABEL: Record<keyof typeof HATS | Cloth, MessageKey> = {
  red: "personal.colour.red",
  rust: "personal.colour.rust",
  ochre: "personal.colour.ochre",
  green: "personal.colour.green",
  teal: "personal.colour.teal",
  blue: "personal.colour.blue",
  purple: "personal.colour.purple",
  slate: "personal.colour.slate",
  "red-brown": "personal.colour.redBrown",
  rose: "personal.colour.rose",
  brown: "personal.colour.brown",
  black: "personal.colour.black",
};

const SWATCH_STEP: Record<string, number> = { ArrowDown: 1, ArrowRight: 1, ArrowUp: -1, ArrowLeft: -1 };

/** One colour choice as swatches: the theme's own colour first, then the closed palette, each named for a reader. */
export function Swatches<Colour extends keyof typeof COLOUR_LABEL>({
  label,
  palette,
  value,
  onChange,
  unchosen = "personal.themeDefault",
}: {
  label: string;
  /** What it is called when no colour is chosen. */
  unchosen?: MessageKey;
  palette: Record<Colour, string>;
  value: Colour | null;
  onChange: (value: Colour | null) => void;
}) {
  const choices: [Colour | null, string][] = [
    [null, t(unchosen)],
    ...(Object.keys(palette) as Colour[]).map((item): [Colour, string] => [item, t(COLOUR_LABEL[item])]),
  ];
  const colours = Object.values<string>(palette);
  const wheel = [...colours, colours[0]].join(", ");
  const id = useId();
  // The radio pattern (WAI-ARIA): one tab stop, the chosen swatch; arrow keys, Home and End choose and move the focus.
  const at = Math.max(
    0,
    choices.findIndex(([item]) => item === value),
  );
  const onKey = (event: KeyboardEvent<HTMLDivElement>) => {
    const step = SWATCH_STEP[event.key];
    let next = -1;
    if (step !== undefined) next = (at + step + choices.length) % choices.length;
    else if (event.key === "Home") next = 0;
    else if (event.key === "End") next = choices.length - 1;
    const choice = choices[next];
    if (choice === undefined) return;
    event.preventDefault();
    onChange(choice[0]);
    event.currentTarget.querySelectorAll<HTMLElement>('[role="radio"]')[next]?.focus();
  };
  return (
    <div className="space-y-1 text-sm">
      <span id={id} className="sr-only">
        {label}
      </span>
      <div role="radiogroup" aria-labelledby={id} onKeyDown={onKey} className="flex flex-wrap gap-1.5">
        {choices.map(([item, name], index) => (
          // A swatch of a radio group: the shared icon button, painted in the colour it chooses.
          <Button
            key={item ?? "theme"}
            type="button"
            variant="ghost"
            size="icon"
            role="radio"
            aria-checked={value === item}
            tabIndex={index === at ? 0 : -1}
            aria-label={name}
            title={name}
            onClick={() => onChange(item)}
            style={item ? { backgroundColor: palette[item] } : ({ "--wheel": wheel } as CSSProperties)}
            className={cn(
              "size-8 shrink-0 touch-manipulation rounded-full border border-border pointer-coarse:size-11",
              // The app's own colours change with its theme: a wheel of the palette's.
              !item && "bg-[conic-gradient(var(--wheel))]",
              value === item && "ring-2 ring-primary ring-offset-2 ring-offset-background",
            )}
          />
        ))}
      </div>
    </div>
  );
}
