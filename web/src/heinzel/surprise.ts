// "Surprise me" for the first start (canvas boards 17 and 17b): a new look from the choices the drawing already has
// (age, build, beard, hair, hat, shirt, trousers, boots, accessories), never the one you have now, and a new suggested name while
// the name is still the suggestion. Pure functions with the random source passed in, so tests can pin it.
import type { SchemaHeinzelAppearance } from "@/api/client";
import {
  ACCESSORIES,
  AGES,
  BEARDS,
  BUILDS,
  CLOTHES,
  HAIR_STYLES,
  HAIRS,
  HAT_KINDS,
  HATS,
  type HeinzelLook,
  PATTERNS,
  SHIRTS,
} from "@/components/heinzel";

/**
 * The look a person chooses, as hz saves it. What a drawing shows beside it (what the Heinzel does, its mood, the theme)
 * may not stand in it: hz refuses a look with more than its own fields, and nothing would be saved.
 */
export type Look = SchemaHeinzelAppearance & {
  [Drawn in Exclude<keyof HeinzelLook, keyof SchemaHeinzelAppearance>]?: never;
};
export type Random = () => number;

/** Names offered as the suggestion; the first one is what the first start shows. */
export const SUGGESTED_NAMES = ["Helmi", "Fritz", "Mila", "Otto", "Pia", "Kasimir", "Lotte", "Emil"] as const;

export const START_LOOK: Look = {
  age: "grown",
  build: "regular",
  beard: null,
  hat: null,
  shirt: null,
  accessories: [],
};

function pick<T>(items: readonly T[], random: Random): T {
  return items[Math.min(items.length - 1, Math.floor(random() * items.length))] as T;
}

const LATER = ["hat_kind", "hair", "hair_style", "pattern", "trousers", "boots"] as const;
/** What is drawn where nobody chose; the others have a colour of their own then. */
const USUAL: Partial<Record<(typeof LATER)[number], string>> = {
  hat_kind: "pointed",
  hair_style: "short",
  pattern: "plain",
};
const keys = <Key extends string>(palette: Record<Key, unknown>) => Object.keys(palette) as Key[];

/** Whether two looks draw the same figure (an absent choice and a null one are the same). */
export function sameLook(a: Look, b: Look): boolean {
  const accessories = (look: Look) => ACCESSORIES.filter((item) => look.accessories?.includes(item)).join(",");
  return (
    a.age === b.age &&
    a.build === b.build &&
    (a.beard ?? null) === (b.beard ?? null) &&
    (a.hat ?? null) === (b.hat ?? null) &&
    (a.shirt ?? null) === (b.shirt ?? null) &&
    LATER.every((part) => (a[part] ?? USUAL[part]) === (b[part] ?? USUAL[part])) &&
    accessories(a) === accessories(b)
  );
}

/** A hat and a shirt for a new Heinzel in colours nobody wears yet, while there are any; the rest is for you to choose. */
export function freshColours(others: readonly Partial<Look>[], random: Random = Math.random): Look {
  const free = <Key extends string>(all: Key[], taken: (Key | null | undefined)[]) => {
    const left = all.filter((one) => !taken.includes(one));
    return pick(left.length > 0 ? left : all, random);
  };
  // One without a choice of its own wears the theme's red and green.
  const hat = free(keys(HATS), [...others.map((look) => look.hat ?? "red")]);
  const shirt = free(keys(SHIRTS), [...others.map((look) => look.shirt ?? "green")]);
  return { ...START_LOOK, hat, shirt };
}

function roll(random: Random): Look {
  return {
    age: pick(AGES, random),
    build: pick(BUILDS, random),
    beard: pick(BEARDS, random),
    hat: pick(Object.keys(HATS) as (keyof typeof HATS)[], random),
    shirt: pick(Object.keys(SHIRTS) as (keyof typeof SHIRTS)[], random),
    // Most stay a Heinzelmännchen with a pointed hat and brown boots; now and then one is something special.
    hat_kind: random() < 0.6 ? "pointed" : pick(HAT_KINDS, random),
    hair: random() < 0.5 ? null : pick(keys(HAIRS), random),
    hair_style: pick(HAIR_STYLES, random),
    pattern: random() < 0.5 ? "plain" : pick(PATTERNS, random),
    trousers: random() < 0.5 ? null : pick(keys(CLOTHES), random),
    boots: random() < 0.5 ? null : pick(keys(CLOTHES), random),
    accessories: ACCESSORIES.filter(() => random() < 0.15),
  };
}

/** A look that differs from `current`; if the dice keep hitting it, the hat moves on, so a click never repeats. */
export function surpriseLook(current: Look, random: Random = Math.random): Look {
  for (let attempt = 0; attempt < 8; attempt++) {
    const next = roll(random);
    if (!sameLook(next, current)) return next;
  }
  const hats = Object.keys(HATS) as (keyof typeof HATS)[];
  const at = hats.indexOf((current.hat ?? hats[0]) as keyof typeof HATS);
  return { ...roll(random), hat: hats[(at + 1) % hats.length] };
}

/** A suggested name other than `current`. */
export function surpriseName(current: string, random: Random = Math.random): string {
  const others = SUGGESTED_NAMES.filter((name) => name !== current);
  return pick(others, random);
}

export type Meeting = { name: string; suggested: string; look: Look };

/** One Surprise me click: a new look; a new name too, but only while the name is still the suggestion. */
export function surprise(current: Meeting, random: Random = Math.random): Meeting {
  const look = surpriseLook(current.look, random);
  const untouched = current.name.trim() === "" || current.name === current.suggested;
  if (!untouched) return { ...current, look };
  const name = surpriseName(current.suggested, random);
  return { name, suggested: name, look };
}

const nth = <T>(items: readonly T[], place: number): T => items[place % items.length] as T;

/**
 * Who a new Heinzel would be: the first suggested name nobody here has, with a look that always goes with that name. It
 * is no throw of dice, so when hz's answer was lost, asking again asks for the same one.
 */
export function newcomer(taken: readonly string[]): { name: string; look: Look } {
  const free = SUGGESTED_NAMES.findIndex((name) => !taken.includes(name));
  if (free === 0) return { name: SUGGESTED_NAMES[0], look: START_LOOK };
  const at = free > 0 ? free : taken.length;
  return {
    name: free > 0 ? nth(SUGGESTED_NAMES, free) : `${nth(SUGGESTED_NAMES, at)} ${taken.length + 1}`,
    look: {
      age: nth(["old", "grown", "young", "grown"] as const, at),
      build: nth(BUILDS, at),
      beard: nth(BEARDS, at),
      hat: nth(Object.keys(HATS) as (keyof typeof HATS)[], at),
      shirt: nth(Object.keys(SHIRTS) as (keyof typeof SHIRTS)[], at + 6),
      accessories: at % 3 === 0 ? ["scarf"] : [],
    },
  };
}
