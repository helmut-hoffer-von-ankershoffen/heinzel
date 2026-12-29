// The look editor of a Heinzel: the figure, whose hat, beard, shirt and trousers are pressed to change them, and below it
// the choices of the part that was pressed, with the parts too small to press there or not to be seen. Meet your first
// Heinzelmännchen and the Heinzel's page share it, so there is one look editor, not two.
import { type KeyboardEvent, type ReactNode, useId } from "react";
import { HeinzelAvatar } from "@/components/HeinzelAvatar";
import type { HeinzelState, Mood } from "@/components/heinzel";
import {
  ACCESSORIES,
  AGES,
  BEARDS,
  BUILDS,
  bornBeard,
  CLOTHES,
  HAIR_STYLES,
  HAIRS,
  HAT_KINDS,
  HATS,
  headTop,
  PATTERNS,
  SHIRTS,
  viewBox,
} from "@/components/heinzel";
import { Button } from "@/components/ui/button";
import { appearanceLook } from "@/heinzel/look";
import { AGE_LABEL, BEARD_LABEL, BUILD_LABEL, Swatches } from "@/heinzel/lookChoices";
import type { Look } from "@/heinzel/surprise";
import { type MessageKey, t } from "@/i18n";
import { cn } from "@/lib/utils";

export const PARTS = ["hat", "hair", "beard", "shirt", "trousers", "boots", "build", "age", "accessories"] as const;
export type PartId = (typeof PARTS)[number];

/** The parts one can press on the figure itself. */
const ON_FIGURE = ["hat", "beard", "shirt", "trousers"] as const;

/**
 * Where each of them sits, as canvas y ranges (the drawing is one canvas, no new art). Together they are the whole
 * figure, and each is at least 160 high: 45 px for a finger where the drawing is 144 px wide.
 */
function areas(look: Look): Record<(typeof ON_FIGURE)[number], { top: number; height: number }> {
  const top = Number(viewBox(look.age, "full", look.accessories ?? []).split(" ")[1]);
  const high = 860 - top;
  const range = (from: number, to: number) => ({
    top: ((from - top) / high) * 100,
    height: ((to - from) / high) * 100,
  });
  return {
    hat: range(Math.min(headTop(look.age), 100), 325),
    beard: range(325, 500),
    shirt: range(500, 690),
    trousers: range(690, 860),
  };
}

const partLabel = (part: PartId) => t(`meet.part.${part}` as MessageKey);

const HAT_KIND_LABEL = Object.fromEntries(HAT_KINDS.map((one) => [one, `personal.hatKind.${one}`])) as Record<
  (typeof HAT_KINDS)[number],
  MessageKey
>;
const HAIR_STYLE_LABEL = Object.fromEntries(HAIR_STYLES.map((one) => [one, `personal.hairStyle.${one}`])) as Record<
  (typeof HAIR_STYLES)[number],
  MessageKey
>;
const PATTERN_LABEL = Object.fromEntries(PATTERNS.map((one) => [one, `personal.pattern.${one}`])) as Record<
  (typeof PATTERNS)[number],
  MessageKey
>;
const HAIR_NAMES = Object.keys(HAIRS) as (keyof typeof HAIRS)[];
const HAIR_LABEL = Object.fromEntries(HAIR_NAMES.map((one) => [one, `personal.hair.${one}`])) as Record<
  keyof typeof HAIRS,
  MessageKey
>;

const NEXT_KEYS: Record<string, number> = { ArrowDown: 1, ArrowRight: 1, ArrowUp: -1, ArrowLeft: -1 };

/**
 * One choice of a part, as radios: one tab stop (the chosen part, else the first), arrow keys move the choice and the
 * focus, Home and End go to the first and the last.
 */
function PartRadios({
  parts,
  part,
  label,
  onPart,
  className,
  children,
}: {
  parts: readonly PartId[];
  part: PartId;
  label: string;
  onPart: (part: PartId) => void;
  className: string;
  children: (id: PartId, props: { role: "radio"; "aria-checked": boolean; tabIndex: number }) => ReactNode;
}) {
  const at = parts.indexOf(part);
  const onKey = (event: KeyboardEvent<HTMLDivElement>) => {
    const step = NEXT_KEYS[event.key];
    let next: number;
    if (step !== undefined) next = (Math.max(at, 0) + step + parts.length) % parts.length;
    else if (event.key === "Home") next = 0;
    else if (event.key === "End") next = parts.length - 1;
    else return;
    const target = parts[next];
    if (target === undefined) return;
    event.preventDefault();
    onPart(target);
    event.currentTarget.querySelectorAll<HTMLElement>('[role="radio"]')[next]?.focus();
  };
  return (
    <div role="radiogroup" aria-label={label} className={className} onKeyDown={onKey}>
      {parts.map((id, index) =>
        children(id, { role: "radio", "aria-checked": part === id, tabIndex: index === Math.max(at, 0) ? 0 : -1 }),
      )}
    </div>
  );
}

const CHOICE =
  "inline-flex min-h-11 cursor-pointer items-center gap-2 rounded-lg border border-border px-3 text-sm has-checked:border-primary has-checked:bg-primary/10";

/** What the chosen part can be. */
function Choices({ part, look, onLook }: { part: PartId; look: Look; onLook: (look: Look) => void }) {
  const name = useId();
  const radios = <Item extends string>(
    items: readonly Item[],
    labels: Record<Item, MessageKey>,
    value: Item | null,
    set: (item: Item) => void,
    what = partLabel(part),
  ) => (
    <div role="radiogroup" aria-label={what} className="flex flex-wrap gap-2">
      {items.map((item) => (
        <label key={item} className={CHOICE}>
          <input type="radio" name={`${name}-${what}`} checked={value === item} onChange={() => set(item)} />
          {t(labels[item])}
        </label>
      ))}
    </div>
  );
  switch (part) {
    case "hat":
      return look.age === "baby" ? (
        <p className="flex min-h-11 items-center text-sm">{t("meet.babyHat")}</p>
      ) : (
        <div className="flex flex-col gap-3">
          {radios(
            HAT_KINDS,
            HAT_KIND_LABEL,
            look.hat_kind ?? "pointed",
            (hat_kind) => onLook({ ...look, hat_kind }),
            t("personal.hatKind"),
          )}
          <Swatches
            label={partLabel(part)}
            palette={HATS}
            value={look.hat ?? null}
            // Who wants a blue hat wants to see one: a colour puts the usual hat back on, as in the chat.
            onChange={(hat) => onLook({ ...look, hat, hat_kind: look.hat_kind === "none" ? null : look.hat_kind })}
          />
        </div>
      );
    case "hair":
      return (
        <div className="flex flex-col gap-3">
          {radios(
            HAIR_STYLES,
            HAIR_STYLE_LABEL,
            look.hair_style ?? "short",
            (hair_style) => onLook({ ...look, hair_style }),
            t("personal.hairStyle"),
          )}
          {radios(
            ["usual", ...HAIR_NAMES],
            { ...HAIR_LABEL, usual: "personal.usual" },
            look.hair ?? "usual",
            (hair) => onLook({ ...look, hair: hair === "usual" ? null : hair }),
            t("personal.hair"),
          )}
        </div>
      );
    case "trousers":
    case "boots": {
      // Each by its name: a computed key would take any field past the type of a look.
      const wear = (chosen: Look["boots"]) =>
        onLook(part === "boots" ? { ...look, boots: chosen } : { ...look, trousers: chosen });
      return (
        <Swatches
          label={partLabel(part)}
          palette={CLOTHES}
          value={look[part] ?? null}
          unchosen="personal.usual"
          onChange={wear}
        />
      );
    }
    case "shirt":
      return (
        <div className="flex flex-col gap-3">
          <Swatches
            label={partLabel(part)}
            palette={SHIRTS}
            value={look.shirt ?? null}
            onChange={(shirt) => onLook({ ...look, shirt })}
          />
          {radios(
            PATTERNS,
            PATTERN_LABEL,
            look.pattern ?? "plain",
            (pattern) => onLook({ ...look, pattern }),
            t("personal.pattern"),
          )}
        </div>
      );
    case "age":
      return radios(AGES, AGE_LABEL, look.age, (age) => onLook({ ...look, age }));
    case "build":
      return radios(BUILDS, BUILD_LABEL, look.build, (build) => onLook({ ...look, build }));
    case "beard":
      // Both in one place, so the choices are as high for a baby and nothing below them moves.
      return (
        <div className="grid *:col-start-1 *:row-start-1">
          {look.age === "baby" && (
            <p className="flex min-h-11 items-center self-start text-sm">{t("meet.babyBeard")}</p>
          )}
          <div className={cn(look.age === "baby" && "invisible")}>
            {radios(BEARDS, BEARD_LABEL, look.beard ?? bornBeard(look.age), (beard) => onLook({ ...look, beard }))}
          </div>
        </div>
      );
    case "accessories":
      return (
        <fieldset className="flex flex-wrap gap-2">
          <legend className="sr-only">{partLabel(part)}</legend>
          {ACCESSORIES.map((accessory) => (
            <label key={accessory} className={CHOICE}>
              <input
                type="checkbox"
                checked={(look.accessories ?? []).includes(accessory)}
                onChange={(event) =>
                  onLook({
                    ...look,
                    accessories: event.target.checked
                      ? [...(look.accessories ?? []), accessory]
                      : (look.accessories ?? []).filter((item) => item !== accessory),
                  })
                }
              />
              {t(`personal.accessory.${accessory}`)}
            </label>
          ))}
        </fieldset>
      );
  }
}

/** The whole figure, as wide as `className` says and as high as this look is. */
export function Figure({
  name,
  look,
  state,
  mood,
  className,
  children,
}: {
  /** Whose it is, for a reader; without it the picture is decoration. */
  name?: string;
  look: Look;
  state?: HeinzelState;
  /** How it is: drawn with the look, and never a part of it. */
  mood?: Mood;
  className: string;
  children?: ReactNode;
}) {
  const [, , wide, high] = viewBox(look.age, "full", look.accessories ?? []).split(" ");
  return (
    <span
      className={cn("relative block shrink-0 [&&_svg]:size-full", className)}
      style={{ aspectRatio: `${wide} / ${high}` }}
    >
      <HeinzelAvatar
        label={name && t("meet.figure", { name })}
        {...appearanceLook(look)}
        state={state}
        mood={mood}
        className="size-full"
      />
      {children}
    </span>
  );
}

/** The whole figure; its hat, beard, shirt and trousers are pressed to change them. */
export function LookFigure({
  name,
  look,
  part,
  onPart,
  state,
  mood,
}: {
  name: string;
  look: Look;
  /** The part whose choices stand below. */
  part: PartId;
  onPart: (part: PartId) => void;
  state?: HeinzelState;
  mood?: Mood;
}) {
  const place = areas(look);
  return (
    <Figure name={name} look={look} state={state} mood={mood} className="w-36">
      <PartRadios
        parts={ON_FIGURE}
        part={part}
        label={t("meet.figureParts")}
        onPart={onPart}
        className="absolute inset-0"
      >
        {(id, radio) => (
          // The shared button as a radio: the figure's parts hold no radio input.
          <Button
            key={id}
            {...radio}
            type="button"
            variant="ghost"
            aria-label={t("meet.change", { part: partLabel(id).toLowerCase() })}
            title={t("meet.change", { part: partLabel(id).toLowerCase() })}
            onClick={() => onPart(id)}
            style={{
              top: `${place[id as keyof typeof place].top}%`,
              height: `${place[id as keyof typeof place].height}%`,
            }}
            className={cn(
              "absolute inset-x-0 h-auto rounded-xl hover:bg-primary/10",
              part === id && "bg-primary/10 ring-2 ring-primary/60",
            )}
          />
        )}
      </PartRadios>
    </Figure>
  );
}

/** Which part to change, and what it can be. */
export function LookParts({
  look,
  part,
  onPart,
  onLook,
}: {
  look: Look;
  part: PartId;
  onPart: (part: PartId) => void;
  onLook: (look: Look) => void;
}) {
  return (
    <div className="flex min-w-0 flex-col gap-3">
      <PartRadios
        parts={PARTS}
        part={part}
        label={t("meet.parts")}
        onPart={onPart}
        className="flex flex-wrap gap-x-1 border-b border-border"
      >
        {(id, radio) => (
          <Button
            key={id}
            {...radio}
            type="button"
            variant="ghost"
            onClick={() => onPart(id)}
            className={cn(
              "h-11 rounded-b-none border-b-2 border-transparent px-2 font-normal @lg:px-3",
              part === id && "border-primary font-medium",
            )}
          >
            {partLabel(id)}
          </Button>
        )}
      </PartRadios>
      <Choices part={part} look={look} onLook={onLook} />
    </div>
  );
}
