// Heinzelmännchen's picture, an original drawing in a flat, friendly emoji style: a round yellow face with big shiny
// eyes, rosy cheeks and a smile, rounded ears, a scalloped fringe, a shirt with a belt, trousers and boots. A person
// styles each Heinzelmännchen with five choices: its age (which also sets the cap: none for a baby, then small, medium
// and tall), its beard, its hat's colour, its shirt's colour and its build. Its state shows in its face, its posture
// and a small badge (asleep, working, thinking, waiting for you, blocked, done).
//
// Accessories are data on top of the look: a list from a closed set (umbrella, sunglasses, scarf) that anything can
// set, e.g. a weather plugin dressing a Heinzelmännchen for rain, sun and cold. `parseAccessories` validates it (unknown
// names are dropped, duplicates collapse), the drawing layers each accessory onto the full figure and the bust, and
// every age and build wears every accessory, a baby included (see ACCESSORIES). With none, the drawing is unchanged.
//
// The drawing is a full figure on a 512 by 860 canvas; its top 512 by 512 square is the head-and-shoulders crop that
// small slots and the icons show. `make icons` writes heinzel.svg (the default one, cropped: the favicon and the small
// icons) and heinzel-swarm.svg (a busy group, the product's logo) from here; everything else is made from those.
// Plain TypeScript with no imports, so node runs this file as it is.

/** A palette whose every colour is at least 3:1 against both a light and a dark background. */
export const SHIRTS = {
  green: "#43A047",
  blue: "#1E88E5",
  purple: "#8E5BD8",
  "red-brown": "#B5532F",
  ochre: "#B7841C",
  teal: "#1F9488",
  slate: "#64748B",
  rose: "#D9567C",
} as const;
export const HATS = {
  red: "#E8572A",
  rust: "#B5532F",
  ochre: "#B7841C",
  green: "#43A047",
  teal: "#1F9488",
  blue: "#1E88E5",
  purple: "#8E5BD8",
  slate: "#64748B",
} as const;
/** What trousers and boots come in; without a choice they are brown, as they always were. */
export const CLOTHES = { ...SHIRTS, red: "#E8572A", brown: "#8D6248", black: "#3A3D44" } as const;
export type Cloth = keyof typeof CLOTHES;
/** Hair, brows and beard have one colour; without a choice the age sets it. */
export const HAIRS = {
  blond: { hair: "#EDB22F", brow: "#B9801C", light: "#F6C95A" },
  ginger: { hair: "#D9622B", brow: "#9C3F14", light: "#EE8B58" },
  brown: { hair: "#8B5A2B", brow: "#5E3A17", light: "#B07A45" },
  black: { hair: "#35302F", brow: "#1A1718", light: "#5F5755" },
  grey: { hair: "#9AA0A6", brow: "#6B7076", light: "#C3C8CC" },
  white: { hair: "#ECEAE3", brow: "#B5AE9E", light: "#FFFFFF" },
} as const;
export type Hair = keyof typeof HAIRS;
export const HAIR_STYLES = ["short", "long", "curls", "braids"] as const;
export type HairStyle = (typeof HAIR_STYLES)[number];
/** Kinds of hat, all in the hat's colour; a straw hat has it as its band. A baby has none, whatever is asked. */
export const HAT_KINDS = ["pointed", "bobble", "cap", "straw", "top-hat", "none"] as const;
export type HatKind = (typeof HAT_KINDS)[number];
export const PATTERNS = ["plain", "stripes", "dots", "checks"] as const;
export type Pattern = (typeof PATTERNS)[number];
export type Shirt = keyof typeof SHIRTS;
export type Hat = keyof typeof HATS;

export const AGES = ["baby", "young", "grown", "old"] as const;
export type Age = (typeof AGES)[number];
export const BEARDS = ["none", "short", "medium", "long"] as const;
export type Beard = (typeof BEARDS)[number];
export const BUILDS = ["slim", "regular", "round"] as const;
export type Build = (typeof BUILDS)[number];
export const STATES = [
  "idle",
  "working",
  "thinking",
  "waiting",
  "blocked",
  "done",
  // The states of one kind of chat (the backend's `activity`): each has its own pose and badge shape, never colour
  // alone. Hammering is "working", watching is "waiting on others"; asleep has a Zz, dozing is idle where nobody looks.
  "hammering",
  "overloaded",
  "watching",
  "paused",
  "asleep",
  "dozing",
] as const;
export type HeinzelState = (typeof STATES)[number];
/**
 * How a Heinzelmännchen feels, worked out by hz from what really happened (ADR 0221). A state is what it does, a mood
 * is how it is: the pose and the badge follow the state, the face follows the mood, and one at rest shows its mood
 * with all of itself. Without a mood the drawing is as it always was.
 *
 * Each has a shape of its own that a tiny slot still shows, never a colour alone: both hands up, teeth, a closed smile,
 * eyes to the ceiling above a small flat mouth, white eyes that look aside, a hat that hangs, a raised hand with a lifebuoy, closed eyes.
 */
export const MOODS = ["overjoyed", "happy", "calm", "bored", "restless", "down", "needs-help", "asleep"] as const;
export type Mood = (typeof MOODS)[number];
/**
 * What a Heinzelmännchen can wear or carry beyond its five choices, in the order they are layered. A closed set:
 * adding one is a code change, never something a plugin invents. Every age and build wears all of them. A baby too:
 * baby sunglasses and a baby umbrella are real and cute, the drawing scales them with the head, and a baby's cap-less
 * head leaves the umbrella and the scarf nothing to collide with.
 */
export const ACCESSORIES = ["umbrella", "sunglasses", "glasses", "scarf", "feather"] as const;
export type Accessory = (typeof ACCESSORIES)[number];

/** How a screen reader hears each accessory, appended to the avatar's name when it has one. */
export const ACCESSORY_LABEL: Record<Accessory, string> = {
  umbrella: "with an umbrella",
  sunglasses: "wearing sunglasses",
  glasses: "wearing glasses",
  scarf: "wearing a scarf",
  feather: "with a feather",
};

export function isAccessory(value: unknown): value is Accessory {
  return typeof value === "string" && (ACCESSORIES as readonly string[]).includes(value);
}

/**
 * Accessories from untrusted data (a plugin's contribution, a stored profile): the known names once each, in layering
 * order. Anything else (an unknown name, a non-string, a non-list) is dropped, so bad data dresses nobody rather than
 * breaking the picture.
 */
export function parseAccessories(value: unknown): Accessory[] {
  const given = Array.isArray(value) ? value : [];
  return ACCESSORIES.filter((accessory) => given.includes(accessory));
}

export const VIEWS = ["full", "bust", "head"] as const;
export type View = (typeof VIEWS)[number];

/** The bust's square (x, y, side) on the canvas: the head, its cap and the shoulders, tight for each age's cap. */
const BUST: Record<Age, [number, number, number]> = {
  baby: [95, 190, 322],
  young: [80, 160, 352],
  grown: [47.5, 95, 417],
  old: [0, 0, 512],
};

/** The umbrella's canopy: half width, height, and how far above the cap's top its rim sits (behind the head). */
const CANOPY = { half: 170, height: 84, rim: -40 };
/** Where the umbrella's pole is held, and where its canopy is centred horizontally. */
const GRIP = { x: 430, y: 600, canopyX: 335 };

/** The canvas y of the top of the head's drawing (the cap's tip, or the crown for a baby). */
export function headTop(age: Age): number {
  return 173 + 0.75 * Math.min(BY_AGE[age].tip ?? 38, 38);
}

/** The canvas y of the top of the umbrella's canopy for this age, with room for its tilt. */
function umbrellaTop(age: Age): number {
  return Math.floor(headTop(age) - CANOPY.rim - CANOPY.height - 14 - 70);
}

/**
 * The viewBox of a Heinzelmännchen of this age: the whole figure, or its bust. An umbrella reaches above the head, so
 * with one the box grows upwards to hold it (the bust stays square).
 */
export function viewBox(age: Age = "grown", view: View = "full", accessories: readonly Accessory[] = []): string {
  const top = parseAccessories(accessories).includes("umbrella") ? umbrellaTop(age) : Number.POSITIVE_INFINITY;
  if (view === "full") {
    const y = Math.min(0, top);
    return `0 ${y} 512 ${860 - y}`;
  }
  const [x, y, side] = BUST[age];
  // The head: the bust without most of its shoulders, for the tiniest slots.
  if (view === "head") return `${x + side * 0.12} ${y + side * 0.03} ${side * 0.76} ${side * 0.76}`;
  const reach = accessories.includes("umbrella") ? GRIP.canopyX + CANOPY.half + 10 : 0;
  const grow = Math.max(0, y - top, 2 * (reach - (x + side)));
  return `${x - grow / 2} ${y - grow} ${side + grow} ${side + grow}`;
}

/** How a Heinzelmännchen looks. A baby has no beard, whatever is asked. */
export type HeinzelLook = {
  age?: Age;
  beard?: Beard;
  hat?: Hat;
  hat_kind?: HatKind;
  hair?: Hair;
  hair_style?: HairStyle;
  shirt?: Shirt;
  pattern?: Pattern;
  trousers?: Cloth;
  boots?: Cloth;
  build?: Build;
  state?: HeinzelState;
  mood?: Mood;
  /** Accessories to layer on, data only; unknown names are ignored (parseAccessories). */
  accessories?: readonly Accessory[];
  theme?: ThemeLook;
};

/** A theme dresses defaults and adds checked original SVG layers; personal look choices still win. */
export type ThemeLook = {
  palette?: Partial<Record<"hat" | "shirt" | "scarf", string>>;
  decorations?: readonly "snow"[];
  assets?: Partial<Record<`hat-${Exclude<Age, "baby">}` | `outfit-${Age}`, string>>;
};

type AgeLook = { tip: number | null; hair: string; brow: string; light: string; eye: number; beard: Beard };

/** What age sets: the cap's tip (none for a baby), hair and beard colour, the eyes' size and the beard it starts with. */
const BY_AGE: Record<Age, AgeLook> = {
  baby: { tip: null, hair: "#EDB22F", brow: "#B9801C", light: "#F6C95A", eye: 26, beard: "none" },
  young: { tip: 10, hair: "#E3A12B", brow: "#A86F17", light: "#F0BE55", eye: 24, beard: "none" },
  grown: { tip: -90, hair: "#B5651D", brow: "#7A3F12", light: "#CF8640", eye: 22, beard: "short" },
  old: { tip: -216, hair: "#ECEAE3", brow: "#B5AE9E", light: "#FFFFFF", eye: 20, beard: "long" },
};

/** The beard an age starts with, which a Heinzel wears until somebody chooses another. */
export const bornBeard = (age: Age): Beard => BY_AGE[age].beard;

type BuildLook = { head: number; shoulder: number; belly: number; hem: number };

/** What build sets: the head's width and the body's shoulders, belly and hem (half widths). */
const BY_BUILD: Record<Build, BuildLook> = {
  slim: { head: 0.93, shoulder: 92, belly: 100, hem: 104 },
  regular: { head: 1, shoulder: 108, belly: 134, hem: 128 },
  round: { head: 1.07, shoulder: 118, belly: 172, hem: 148 },
};

/** A beard's reach in the face's own coordinates: how far down and how far out. */
const BEARD_SIZE: Record<Exclude<Beard, "none">, { bottom: number; half: number }> = {
  short: { bottom: 404, half: 150 },
  medium: { bottom: 462, half: 160 },
  long: { bottom: 530, half: 166 },
};

export type Shape = (
  | { kind: "path"; d: string; fill: string; stroke?: string; width?: number }
  | { kind: "circle"; cx: number; cy: number; r: number; fill: string }
  | { kind: "group"; transform: string; children: Shape[] }
  | { kind: "image"; href: string; x: number; y: number; width: number; height: number }
) & { part?: Part; accessory?: Accessory };

/** Parts the avatar can move on their own (idle life): the state's badge, the eyes, the hat, the waving hand. */
export type Part = "badge" | "eyes" | "hat" | "wave";

/** The shapes tagged as one part, e.g. all of a cap's pieces, so they move together. */
function tag(part: Part, shapes: Shape[]): Shape[] {
  return shapes.map((shape) => ({ ...shape, part }));
}

const FACE = "#FFD45E";
const EAR = "#F2B547";
const INK = "#3D2A16";
const CHEEK = "#FFAE7F";
const MOUTH = "#8B3A2A";
const WHITE = "#FFFFFF";
const TROUSERS = "#6D4C41";
const BOOTS = "#3E2723";
const BELT = "#5D3A1A";
const BUCKLE = "#F2B233";

function path(d: string, fill: string): Shape {
  return { kind: "path", d, fill };
}

function circle(cx: number, cy: number, r: number, fill: string): Shape {
  return { kind: "circle", cx, cy, r, fill };
}

function line(d: string, colour: string, width: number): Shape {
  return { kind: "path", d, fill: "none", stroke: colour, width };
}

/** A colour mixed with black (amount < 0) or white (amount > 0). */
function mix(hex: string, amount: number): string {
  if (hex.length === 4) hex = `#${[...hex.slice(1)].map((value) => value + value).join("")}`;
  const target = amount < 0 ? 0 : 255;
  const channels = [1, 3, 5].map((i) => {
    const value = Number.parseInt(hex.slice(i, i + 2), 16);
    return Math.round(value + (target - value) * Math.abs(amount));
  });
  return `#${channels.map((value) => value.toString(16).padStart(2, "0").toUpperCase()).join("")}`;
}

/** A round badge at the top right of the bust, with a mark drawn in white (drawn for a 512 square). */
function badge(age: Age, colour: string, mark: Shape[]): Shape[] {
  const [x, y, side] = BUST[age];
  const transform = `translate(${x} ${y}) scale(${+(side / 512).toFixed(4)})`;
  return [{ kind: "group", transform, children: [circle(440, 84, 56, colour), ...mark], part: "badge" }];
}

function signs(age: Age, state: HeinzelState): Shape[] {
  const mark = (colour: string, shapes: Shape[]) => badge(age, colour, shapes);
  switch (state) {
    case "thinking":
      return mark("#8E5BD8", [circle(414, 86, 9, WHITE), circle(440, 86, 9, WHITE), circle(466, 86, 9, WHITE)]);
    case "waiting":
      return mark("#1E88E5", [
        line("M424 70 Q424 50 440 50 Q458 50 458 68 Q458 82 440 88 L440 98", WHITE, 12),
        circle(440, 118, 7, WHITE),
      ]);
    case "blocked":
      return mark("#D9534F", [line("M440 52 L440 96", WHITE, 13), circle(440, 118, 8, WHITE)]);
    case "done":
      return mark("#2E9E5B", [line("M416 86 L434 104 L466 68", WHITE, 13)]);
    case "hammering":
      return mark("#00796B", [line("M424 112 L450 70", WHITE, 10), line("M430 60 L474 76", WHITE, 18)]);
    case "overloaded":
      return mark("#D84315", [
        path("M414 62 H466 V108 H414 Z", WHITE),
        line("M414 78 H466", "#D84315", 8),
        line("M440 62 V78", "#D84315", 8),
      ]);
    case "watching":
      return mark("#546E7A", [
        circle(440, 84, 30, WHITE),
        line("M440 84 V62", "#546E7A", 8),
        line("M440 84 L456 94", "#546E7A", 8),
      ]);
    case "paused":
      return mark("#8D6E00", [line("M424 62 V106", WHITE, 14), line("M456 62 V106", WHITE, 14)]);
    case "asleep":
      return mark("#5C6BC0", [
        line("M410 70 H442 L410 106 H442", WHITE, 11),
        line("M454 54 H474 L454 76 H474", WHITE, 8),
      ]);
    default:
      return [];
  }
}

/** A lifebuoy: it asks for help, and that is all right. */
function lifebuoy(age: Age): Shape[] {
  const [red, x, y] = ["#D9534F", 440, 84];
  const band = (dx: number, dy: number) =>
    line(`M${x + dx * 26} ${y + dy * 26} L${x + dx * 50} ${y + dy * 50}`, red, 24);
  return badge(age, red, [
    circle(x, y, 50, WHITE),
    band(0.71, 0.71),
    band(-0.71, 0.71),
    band(0.71, -0.71),
    band(-0.71, -0.71),
    circle(x, y, 22, red),
    circle(x, y, 17, WHITE),
  ]);
}

const FRAME = "#2B2B38";
const LENS = "#171722";
const GLINT = "#9AA5CE";
const CANOPY_COLOUR = "#2F80ED";
const STRAW = "#E3BC62";
const POLE = "#5D4037";
const SCARF = "#C0392B";
const SCARF_STRIPE = "#F3E5C8";

/** Wraps shapes as one accessory's layer, so a drawing can say (and a test check) which shapes it added. */
function layer(accessory: Accessory, children: Shape[], transform = "translate(0 0)"): Shape {
  return { kind: "group", transform, children, accessory };
}

/** Sunglasses over the eyes, in the head's own coordinates: two dark lenses, a bridge, arms to the ears, a glint. */
function sunglasses(): Shape {
  const lens = (cx: number) => {
    const [l, r] = [cx - 52, cx + 52];
    return path(
      `M${l} 264 Q${l} 250 ${l + 14} 250 H${r - 14} Q${r} 250 ${r} 264 V286 Q${r} 312 ${r - 26} 312 H${l + 26} ` +
        `Q${l} 312 ${l} 286 Z`,
      LENS,
    );
  };
  return layer("sunglasses", [
    line("M150 262 L102 254", FRAME, 8),
    line("M362 262 L410 254", FRAME, 8),
    lens(202),
    lens(310),
    line("M252 266 Q256 258 260 266", FRAME, 8),
    line("M170 296 L188 268", GLINT, 6),
    line("M278 296 L296 268", GLINT, 6),
  ]);
}

/** Glasses to read with: two thin rims, so the eyes stay to be seen. */
function glasses(): Shape {
  const rim = (cx: number) =>
    line(`M${cx - 38} 276 A38 38 0 1 0 ${cx + 38} 276 A38 38 0 1 0 ${cx - 38} 276 Z`, FRAME, 8);
  return layer("glasses", [
    rim(202),
    rim(310),
    line("M240 270 Q256 260 272 270", FRAME, 8),
    line("M164 270 L108 256", FRAME, 7),
    line("M348 270 L404 256", FRAME, 7),
  ]);
}

/** A feather behind the hat's band, or in the hair; never in the colour of the hat it stands on. */
function feather(hat: string, small: boolean): Shape {
  const colour = [HATS.green, HATS.teal].some((each) => each === hat) ? BUCKLE : HATS.green;
  return layer(
    "feather",
    [
      path("M358 164 C346 96 372 26 436 -8 C452 58 432 126 376 168 Z", colour),
      path("M358 164 C346 96 372 26 436 -8 C410 50 388 104 370 166 Z", mix(colour, 0.35)),
      line("M362 178 C376 116 398 62 430 6", mix(colour, -0.4), 6),
    ],
    small ? "translate(40 60) scale(0.85)" : undefined,
  );
}

/** The umbrella, held in the right hand and tilted over the head; drawn behind the head and arm, so the cap shows under it. */
function umbrella(age: Age): Shape {
  const centre = { x: GRIP.canopyX, y: headTop(age) - CANOPY.rim };
  const [dx, dy] = [centre.x - GRIP.x, GRIP.y - centre.y];
  const length = Math.round(Math.hypot(dx, dy));
  const angle = +((Math.atan2(dx, dy) * 180) / Math.PI).toFixed(2);
  const { half: w, height: h } = CANOPY;
  const third = Math.round(w / 3);
  const dome = path(
    `M${-w} 0 C${-w} ${-h * 0.75} ${-w * 0.45} ${-h} 0 ${-h} C${w * 0.45} ${-h} ${w} ${-h * 0.75} ${w} 0 ` +
      `Q${third * 2} 22 ${third} 0 Q0 22 ${-third} 0 Q${-third * 2} 22 ${-w} 0 Z`,
    CANOPY_COLOUR,
  );
  const rib = mix(CANOPY_COLOUR, -0.25);
  return layer(
    "umbrella",
    [
      line(`M0 0 V${-length + 4}`, POLE, 9),
      group(`translate(0 ${-length})`, [
        dome,
        line(`M0 ${-h} L${-third} 0`, rib, 5),
        line(`M0 ${-h} L${third} 0`, rib, 5),
        circle(0, -h - 6, 8, POLE),
      ]),
    ],
    `translate(${GRIP.x} ${GRIP.y}) rotate(${angle})`,
  );
}

function group(transform: string, children: Shape[]): Shape {
  return { kind: "group", transform, children };
}

/** A scarf wound round the neck, over the beard, with a striped tail hanging down the shirt. */
function scarf(b: BuildLook, colour = SCARF): Shape {
  const [sl, sr] = [256 - b.shoulder, 256 + b.shoulder];
  return layer("scarf", [
    path(`M296 490 L330 494 L338 612 L302 616 Z`, mix(colour, -0.15)),
    line("M300 548 L335 551", SCARF_STRIPE, 9),
    line("M301 580 L336 583", SCARF_STRIPE, 9),
    path(`M${sl + 6} 468 Q256 484 ${sr - 6} 468 L${sr - 2} 492 Q256 516 ${sl + 2} 492 Z`, colour),
    line(`M${sl + 38} 478 Q${sl + 44} 494 ${sl + 40} 500`, SCARF_STRIPE, 8),
    line(`M${sr - 38} 478 Q${sr - 44} 494 ${sr - 40} 500`, SCARF_STRIPE, 8),
  ]);
}

function cap(tip: number, colour: string): Shape[] {
  const rise = 172 - tip;
  return [
    // The crown, over the whole top of the hair, so even the small cap sits snugly.
    path("M94 178 C94 84 168 38 256 38 C344 38 418 84 418 178 Z", colour),
    path(
      `M100 172 C110 ${172 - rise * 0.45} 180 ${tip + rise * 0.15} 270 ${tip} C306 ${tip - 14} 344 ${tip - 2} 362 ` +
        `${tip + 32} C336 ${tip + 22} 312 ${tip + 30} 304 ${tip + 50} C342 ${tip + rise * 0.45} 398 ` +
        `${172 - rise * 0.25} 412 172 Z`,
      colour,
    ),
    path(
      `M304 ${tip + 50} C342 ${tip + rise * 0.45} 398 ${172 - rise * 0.25} 412 172 L370 172 ` +
        `C360 ${172 - rise * 0.3} 330 ${tip + rise * 0.5} 292 ${tip + 70} Z`,
      mix(colour, -0.15),
    ),
    path(
      "M88 176 C150 136 362 136 424 176 C428 196 414 206 398 200 C340 176 172 176 114 200 C98 206 84 196 88 176 Z",
      mix(colour, -0.1),
    ),
  ];
}

/** A hat of another kind than the pointed one, between the brow and the tip its age gives it. */
function otherHat(kind: Exclude<HatKind, "pointed" | "none">, tip: number, colour: string): Shape[] {
  const [dark, light] = [mix(colour, -0.18), mix(colour, 0.55)];
  switch (kind) {
    case "bobble":
      return [
        circle(256, 28, 36, light),
        path("M92 178 C92 78 166 26 256 26 C346 26 420 78 420 178 Z", colour),
        line("M180 134 C186 94 200 66 216 48", dark, 9),
        line("M256 130 V44", dark, 9),
        line("M332 134 C326 94 312 66 296 48", dark, 9),
        path(
          "M84 176 C150 128 362 128 428 176 C434 200 418 214 400 206 C340 180 172 180 112 206 C94 214 78 200 84 176 Z",
          light,
        ),
      ];
    case "cap":
      return [
        path("M94 184 C94 82 168 34 256 34 C344 34 418 82 418 184 Z", colour),
        line("M256 38 C238 78 232 120 232 160", dark, 7),
        circle(256, 34, 11, dark),
        path("M196 172 C290 138 424 146 486 190 C492 206 474 214 456 208 C376 186 286 184 208 200 Z", dark),
      ];
    case "straw":
      return [
        path("M122 176 C118 82 158 40 256 40 C354 40 394 82 390 176 Z", STRAW),
        path("M121 140 C170 118 342 118 391 140 L390 178 C340 156 172 156 122 178 Z", colour),
        path(
          "M22 182 C60 140 452 140 490 182 C494 208 470 214 446 206 C350 178 162 178 66 206 C42 214 18 208 22 182 Z",
          STRAW,
        ),
        line("M60 188 C150 162 362 162 452 188", mix(STRAW, -0.2), 5),
      ];
    case "top-hat": {
      const top = Math.max(tip, -120);
      return [
        path(`M134 176 L120 ${top + 10} Q256 ${top - 26} 392 ${top + 10} L378 176 Z`, colour),
        path(`M120 ${top + 10} Q256 ${top - 26} 392 ${top + 10} Q256 ${top + 42} 120 ${top + 10} Z`, mix(colour, 0.2)),
        path("M131 132 Q256 108 381 132 L378 178 Q256 152 134 178 Z", dark),
        path(
          "M52 180 C110 138 402 138 460 180 C466 204 444 212 424 204 C340 178 172 178 88 204 C68 212 46 204 52 180 Z",
          colour,
        ),
      ];
    }
  }
}

/** Hair that comes down, drawn behind the head: the face, the ears and the beard are in front of it. */
function longHair(style: HairStyle, colour: string): Shape[] {
  const both = (cx: number, cy: number, r: number, fill = colour) => [
    circle(cx, cy, r, fill),
    circle(512 - cx, cy, r, fill),
  ];
  switch (style) {
    case "long":
      return [
        path(
          "M256 60 C120 60 78 150 80 236 C74 330 44 400 62 470 C96 500 158 490 178 440 H334 C354 490 416 500 450 470 " +
            "C468 400 438 330 432 236 C434 150 392 60 256 60 Z",
          colour,
        ),
        line("M84 330 C78 390 74 420 86 462", mix(colour, -0.2), 8),
        line("M428 330 C434 390 438 420 426 462", mix(colour, -0.2), 8),
      ];
    case "curls":
      return [
        ...both(118, 118, 46),
        ...both(88, 180, 44),
        ...both(84, 306, 40),
        ...both(96, 366, 42),
        ...both(80, 336, 12, mix(colour, -0.2)),
        ...both(76, 186, 12, mix(colour, -0.2)),
        ...both(184, 80, 44),
        circle(256, 68, 42, colour),
      ];
    case "braids":
      return [
        ...both(88, 316, 34),
        ...both(74, 366, 32),
        ...both(66, 416, 30),
        ...both(62, 460, 26),
        ...both(60, 520, 22),
        ...both(61, 490, 13, HATS.red),
      ];
    default:
      return [];
  }
}

/** How far the shirt reaches from its middle at a height, from the shoulder (0) to the hem (1). */
function shirtEdge(b: BuildLook, at: number): [number, number] {
  const [p, q] = [at, 1 - at];
  const mixed = (one: number, two: number, three: number, four: number) =>
    q ** 3 * one + 3 * q * q * p * two + 3 * q * p * p * three + p ** 3 * four;
  return [mixed(b.shoulder, b.belly, b.belly, b.hem) - 1, mixed(500, 560, 640, 690)];
}

/** A shirt's pattern, inside its outline and under the belt, the collar and the arms. */
function patternOf(pattern: Pattern, b: BuildLook, colour: string): Shape[] {
  const ink = mix(colour, 0.5);
  const band = (from: number, to: number): Shape => {
    const edge = [from, (from + to) / 2, to].map((at) => shirtEdge(b, at));
    const right = edge.map(([x, y]) => `${(256 + x).toFixed(1)} ${y.toFixed(1)}`);
    const left = edge.map(([x, y]) => `${(256 - x).toFixed(1)} ${y.toFixed(1)}`).reverse();
    return path(`M${[...right, ...left].join(" L")} Z`, ink);
  };
  switch (pattern) {
    case "stripes":
      return [band(0.06, 0.18), band(0.3, 0.41), band(0.53, 0.64), band(0.8, 0.92)];
    case "checks": {
      const narrow = Math.min(b.shoulder, b.hem) - 8;
      const across = [-0.78, -0.26, 0.26, 0.78].map((at) => Math.round(256 + at * narrow));
      return [
        band(0.12, 0.17),
        band(0.38, 0.43),
        band(0.86, 0.91),
        ...across.map((x) => line(`M${x} 500 V682`, ink, 7)),
      ];
    }
    case "dots":
      return [0.1, 0.27, 0.44, 0.88].flatMap((at, row) => {
        const [half, y] = shirtEdge(b, at);
        return [-3, -2, -1, 0, 1, 2, 3]
          .map((column) => (column + (row % 2) / 2) * 46)
          .filter((x) => Math.abs(x) + 12 < half)
          .map((x) => circle(256 + x, Math.round(y), 9, ink));
      });
    default:
      return [];
  }
}

/** Where a hanging cap bends, in the head's own coordinates. */
const bend = (tip: number) => 172 - (172 - tip) * 0.62;

/** The same cap with its tip hanging down at the side. */
function hangingCap(tip: number, colour: string): Shape[] {
  const [rise, top] = [172 - tip, bend(tip)];
  const [x, y] = [Math.min(470, 372 + rise * 0.3), Math.min(212, top + rise * 0.62)];
  const [crown, , , brim] = cap(tip, colour) as [Shape, Shape, Shape, Shape];
  return [
    crown,
    path(
      `M100 172 C106 ${top + rise * 0.22} 168 ${top} 256 ${top} C350 ${top} ${x - 4} ${top + rise * 0.14} ${x + 16} ${y} ` +
        `C${x + 18} ${y + 26} ${x - 22} ${y + 30} ${x - 26} ${y + 4} C${x - 40} ${y - rise * 0.2} 392 ${top + rise * 0.36} ` +
        `364 ${top + rise * 0.36} C392 ${172 - rise * 0.16} 406 ${172 - rise * 0.08} 412 172 Z`,
      colour,
    ),
    path(
      `M${x - 26} ${y + 4} C${x - 40} ${y - rise * 0.2} 392 ${top + rise * 0.36} 364 ${top + rise * 0.36} ` +
        `C352 ${top + rise * 0.3} 330 ${top + rise * 0.22} 300 ${top + rise * 0.2} C360 ${top + rise * 0.14} ${x - 24} ` +
        `${top + rise * 0.26} ${x - 26} ${y + 4} Z`,
      mix(colour, -0.15),
    ),
    brim,
  ];
}

function beardShape(beard: Exclude<Beard, "none">, colour: string): Shape {
  const { bottom: b, half: w } = BEARD_SIZE[beard];
  const [l, r, mid] = [256 - w, 256 + w, 242 + (b - 242) * 0.55];
  return path(
    `M${l} 242 C${l - 10} ${mid} ${256 - w * 0.55} ${b - 18} 256 ${b} C${256 + w * 0.55} ${b - 18} ${r + 10} ` +
      `${mid} ${r} 242 C${r - 30} 300 ${r - 70} 318 256 318 C${l + 70} 318 ${l + 30} 300 ${l} 242 Z`,
    colour,
  );
}

function eyes(state: HeinzelState, size: number): Shape[] {
  if (state === "asleep")
    return [line("M180 276 Q202 292 224 276", INK, 10), line("M288 276 Q310 292 332 276", INK, 10)];
  if (state === "done") return [line("M180 282 Q202 258 224 282", INK, 10), line("M288 282 Q310 258 332 282", INK, 10)];
  const up = state === "thinking" ? -10 : 0;
  return [
    circle(202, 276 + up, size, INK),
    circle(310, 276 + up, size, INK),
    circle(202 + size * 0.35, 266 + up, size * 0.35, WHITE),
    circle(310 + size * 0.35, 266 + up, size * 0.35, WHITE),
  ];
}

function mouth(state: HeinzelState, bearded: boolean, light: string): Shape[] {
  if (!bearded) {
    if (state === "blocked") return [line("M222 352 Q256 332 290 352", MOUTH, 10)];
    if (state === "asleep") return [circle(256, 342, 12, MOUTH)];
    return [
      path(state === "done" ? "M198 318 C208 384 304 384 314 318 Z" : "M206 322 C216 372 296 372 306 322 Z", MOUTH),
    ];
  }
  const lips =
    state === "blocked"
      ? line("M226 354 Q256 336 286 354", MOUTH, 10)
      : path(state === "done" ? "M214 334 C222 382 290 382 298 334 Z" : "M222 336 C230 368 282 368 290 336 Z", MOUTH);
  return [lips, moustache(light)];
}

function moustache(light: string): Shape {
  return path(
    "M256 308 C236 298 202 302 192 322 C212 336 240 328 256 316 C272 328 300 336 320 322 C310 302 276 298 256 308 Z",
    light,
  );
}

const TONGUE = "#E8746A";

/** The brows of a mood, each side drawn from the outside in. */
function moodBrows(mood: Mood, colour: string, width: number): Shape[] {
  switch (mood) {
    case "overjoyed":
      return [line("M172 226 Q202 196 230 218", colour, width), line("M282 218 Q310 196 340 226", colour, width)];
    case "restless": // one up, one flat: it wonders how much longer
      return [line("M174 218 Q200 192 228 210", colour, width), line("M286 230 L336 228", colour, width)];
    case "bored": // soft and a little raised, as one looks up
      return [line("M176 224 Q202 210 228 222", colour, width), line("M284 222 Q310 210 336 224", colour, width)];
    case "down": // up in the middle, soft
      return [line("M172 244 Q198 238 222 216", colour, width), line("M290 216 Q314 238 340 244", colour, width)];
    case "needs-help":
      return [line("M172 222 Q196 206 224 196", colour, width), line("M288 196 Q316 206 340 222", colour, width)];
    default:
      return [line("M178 232 Q202 216 226 230", colour, width), line("M286 230 Q310 216 334 232", colour, width)];
  }
}

function moodEyes(mood: Mood, size: number): Shape[] {
  const both = (draw: (x: number) => Shape[]) => [...draw(202), ...draw(310)];
  switch (mood) {
    case "overjoyed":
      return both((x) => [line(`M${x - 28} 286 Q${x} 240 ${x + 28} 286`, INK, 17)]);
    case "restless":
      return both((x) => [
        circle(x, 274, size + 13, INK),
        circle(x, 274, size + 7, WHITE),
        circle(x + 14, 272, size * 0.68, INK),
      ]);
    case "bored": // to the ceiling, the lower lids a little up
      return both((x) => {
        const round = size + 9;
        const half = Math.round(Math.sqrt(round ** 2 - 11 ** 2));
        const eye = `M${x - half} 285 A${round} ${round} 0 1 1 ${x + half} 285 Z`;
        return [path(eye, WHITE), circle(x + 3, 265, size * 0.66, INK), line(eye, INK, 6)];
      });
    case "down": // open and soft, looking down a little: sad for a moment, never sulking
      return both((x) => [
        circle(x, 284, size + 1, INK),
        circle(x - size * 0.34, 294, size * 0.36, WHITE),
        circle(x + size * 0.36, 276, size * 0.2, WHITE),
      ]);
    case "needs-help":
      return both((x) => [
        circle(x, 274, size + 6, INK),
        circle(x + 9, 262, (size + 6) * 0.38, WHITE),
        circle(x - 8, 284, (size + 6) * 0.2, WHITE),
      ]);
    default:
      return eyes("idle", mood === "happy" ? size + 3 : size);
  }
}

/** The mouth of a mood; with a beard it sits lower, under the moustache. */
function moodMouth(mood: Mood, bearded: boolean, light: string): Shape[] {
  const y = bearded ? 14 : 0;
  const lips = (): Shape[] => {
    switch (mood) {
      case "overjoyed":
        return [
          path(`M184 ${314 + y} C190 ${420 + y} 322 ${420 + y} 328 ${314 + y} Z`, MOUTH),
          path(`M218 ${376 + y} Q256 ${350 + y} 294 ${376 + y} Q256 ${404 + y} 218 ${376 + y} Z`, TONGUE),
          path(`M196 ${314 + y} H316 L310 ${336 + y} H202 Z`, WHITE),
        ];
      case "happy":
        return [
          path(`M188 ${318 + y} C196 ${392 + y} 316 ${392 + y} 324 ${318 + y} Z`, MOUTH),
          path(`M198 ${318 + y} H314 L308 ${342 + y} H204 Z`, WHITE),
        ];
      case "bored":
        return [line(`M238 ${350 + y} H276`, MOUTH, 15)];
      case "restless":
        return [line(`M226 ${354 + y} Q244 ${340 + y} 258 ${352 + y} T292 ${344 + y}`, MOUTH, 15)];
      case "down":
        return [line(`M226 ${360 + y} Q256 ${338 + y} 286 ${360 + y}`, MOUTH, 16)];
      case "needs-help":
        return [
          path(
            `M256 ${326 + y} C284 ${326 + y} 290 ${382 + y} 256 ${382 + y} C222 ${382 + y} 228 ${326 + y} 256 ${326 + y} Z`,
            MOUTH,
          ),
        ];
      default:
        return [line(`M222 ${342 + y} Q256 ${366 + y} 290 ${342 + y}`, MOUTH, 15)];
    }
  };
  return bearded ? [...lips(), moustache(light)] : lips();
}

/** The head in the face's own 512 coordinates (centre 256,236, radius 158): ears, face, hair, beard, cap, features. */
function head(
  age: Age,
  beard: Beard,
  hat: string,
  state: HeinzelState,
  worn: readonly Accessory[],
  snow: boolean,
  { hat_kind = "pointed", hair, hair_style = "short" }: Pick<HeinzelLook, "hat_kind" | "hair" | "hair_style">,
  asset?: Shape,
  mood?: Mood,
): Shape[] {
  const look = { ...BY_AGE[age], ...(hair ? HAIRS[hair] : {}) };
  const dark = worn.includes("sunglasses");
  const brow = age === "old" ? 14 : 10;
  const bearded = beard !== "none";
  // A theme's own hat layer is drawn for the hat that stands.
  const [pointed, bare] = [hat_kind === "pointed", hat_kind === "none" || look.tip === null];
  const hangs = mood === "down" && !asset && pointed;
  const tip = look.tip === null ? 0 : hangs ? bend(look.tip) : look.tip;
  const hatShapes = (): Shape[] => {
    if (look.tip === null || hat_kind === "none") return [];
    if (hat_kind === "pointed") return hangs ? hangingCap(look.tip, hat) : cap(look.tip, hat);
    const shapes = otherHat(hat_kind, look.tip, hat);
    // One that can't hang slips to the side.
    return mood === "down" ? [group("rotate(9 256 176)", shapes)] : shapes;
  };
  return [
    ...longHair(hair_style, look.hair),
    path("M112 226 C82 222 54 230 46 248 C40 264 58 280 86 286 C98 288 108 288 114 286 Z", FACE),
    path("M400 226 C430 222 458 230 466 248 C472 264 454 280 426 286 C414 288 404 288 398 286 Z", FACE),
    path("M108 240 C88 238 70 244 66 254 C64 264 76 272 94 274 C100 275 106 275 110 274 Z", EAR),
    path("M404 240 C424 238 442 244 446 254 C448 264 436 272 418 274 C412 275 406 275 402 274 Z", EAR),
    circle(256, 236, 158, FACE),
    path(
      "M96 246 C84 120 168 48 256 48 C344 48 428 120 416 246 C406 210 386 186 362 174 Q342 218 302 182 " +
        "Q256 226 210 182 Q170 218 150 174 C126 186 106 210 96 246 Z",
      look.hair,
    ),
    ...(bearded ? [beardShape(beard, look.hair)] : []),
    ...(look.tip === null
      ? []
      : tag("hat", [
          ...hatShapes(),
          ...(asset && pointed ? [asset] : []),
          ...(snow && pointed
            ? [
                path(
                  `M228 ${tip + 22} Q264 ${tip - 11} 302 ${tip + 3} L310 ${tip + 22} Q266 ${tip + 17} 234 ${tip + 38} Z`,
                  WHITE,
                ),
              ]
            : []),
        ])),
    ...(worn.includes("feather") ? tag("hat", [feather(bare ? "" : hat, look.tip === null)]) : []),
    circle(160, 318, 24, CHEEK),
    circle(352, 318, 24, CHEEK),
    // Brows: soft and raised; worried when blocked.
    ...(mood
      ? moodBrows(mood, look.brow, brow + 2)
      : state === "blocked"
        ? [line("M176 230 L224 214", look.brow, 11), line("M288 214 L336 230", look.brow, 11)]
        : [line("M178 232 Q202 216 226 230", look.brow, brow), line("M286 230 Q310 216 334 232", look.brow, brow)]),
    // Behind sunglasses the wide eyes of a mood would show above the rim; the brows and the mouth say it there.
    ...tag("eyes", mood && !dark ? moodEyes(mood, look.eye) : eyes(state, look.eye)),
    ...(worn.includes("glasses") ? [glasses()] : []),
    ...(dark ? [sunglasses()] : []),
    ...(mood ? moodMouth(mood, bearded, look.light) : mouth(state, bearded, look.light)),
    ...(snow ? [circle(118, 140, 9, WHITE), circle(394, 105, 7, WHITE), circle(370, 360, 6, WHITE)] : []),
  ];
}

/** A sleeve from the shoulder to a hand at (x, y). */
function arm(shoulder: number, x: number, y: number, sleeve: string): Shape[] {
  const out = x < 256 ? -1 : 1;
  return [
    path(
      `M${shoulder - out * 16} 486 C${shoulder + out * 20} 520 ${x + out * 14} ${y - 50} ${x + out * 18} ${y} ` +
        `L${x - out * 18} ${y} C${x - out * 10} ${y - 50} ${shoulder - out * 30} 540 ${shoulder - out * 40} 500 Z`,
      sleeve,
    ),
    circle(x, y + 8, 24, FACE),
  ];
}

/** An arm held up beside the head, its hand above the ear and inside the bust of this age. */
function raised(age: Age, shoulder: number, sleeve: string): Shape[] {
  const out = shoulder < 256 ? -1 : 1;
  const [x, y] = [256 + out * Math.min(176, BUST[age][2] / 2 - 34), 262];
  return [
    path(
      `M${shoulder - out * 26} 486 C${shoulder + out * 34} 470 ${x + out * 22} 380 ${x + out * 20} ${y + 8} ` +
        `L${x - out * 18} ${y + 8} C${x - out * 18} 370 ${shoulder + out * 10} 420 ${shoulder - out * 40} 462 Z`,
      sleeve,
    ),
    circle(x, y, 32, FACE),
  ];
}

/** The arms of one at rest, by its mood: both up, one up for help, together in front, or down. */
function moodArms(age: Age, mood: Mood, sleeve: string, build: BuildLook, holding: boolean): Shape[] {
  const [left, right] = [256 - build.shoulder, 256 + build.shoulder];
  const pole = arm(right, GRIP.x, GRIP.y, sleeve);
  switch (mood) {
    case "overjoyed":
      return [...raised(age, left, sleeve), ...(holding ? pole : raised(age, right, sleeve))];
    case "needs-help": // the left one, so that the badge at the right stays free
      return [...raised(age, left, sleeve), ...(holding ? pole : arm(right, 256 + build.belly + 12, 640, sleeve))];
    case "bored": // the chin in a hand
      return arms("thinking", sleeve, build, holding);
    case "restless":
      return [...arm(left, 230, 590, sleeve), ...(holding ? pole : arm(right, 282, 590, sleeve))];
    default:
      return arms("idle", sleeve, build, holding);
  }
}

/** The arms for a state: down, holding a tray, a hand raised or at the chin, or together in a little bow. */
function arms(state: HeinzelState, sleeve: string, build: BuildLook, holding: boolean): Shape[] {
  const [left, right] = [256 - build.shoulder, 256 + build.shoulder];
  const rightDown = holding ? arm(right, GRIP.x, GRIP.y, sleeve) : arm(right, 256 + build.belly + 12, 640, sleeve);
  // The right hand down is the one that waves in idle life.
  const down = [...arm(left, 256 - build.belly - 12, 640, sleeve), ...(holding ? rightDown : tag("wave", rightDown))];
  // The right hand holds the umbrella's pole, so it neither waves nor stays down; a working one carries the tray in
  // its left hand alone.
  switch (holding && state === "waiting" ? "idle" : state) {
    case "working":
      // A tray with a mug of something good, carried in both hands: busy helping.
      return [
        ...arm(left, 170, 580, sleeve),
        ...(holding ? rightDown : arm(right, 342, 580, sleeve)),
        path("M120 572 H392 Q404 572 404 584 Q404 596 392 596 H120 Q108 596 108 584 Q108 572 120 572 Z", "#9AA0A6"),
        path("M228 506 H284 V562 Q284 572 274 572 H238 Q228 572 228 562 Z", BUCKLE),
        line("M284 518 Q308 518 308 538 Q308 556 284 556", "#C98A1E", 8),
        path("M222 512 Q222 490 242 494 Q252 480 266 490 Q290 486 288 512 Z", WHITE),
      ];
    case "hammering": {
      // A hammer raised in the right hand, the left hand down: at work on something.
      const hammer = [
        line("M352 560 L392 440", "#8D6E63", 14),
        path("M356 420 L428 446 L418 474 L346 448 Z", "#9AA0A6"),
      ];
      return [
        ...arm(left, 256 - build.belly - 12, 640, sleeve),
        ...(holding ? rightDown : [...arm(right, 342, 580, sleeve), ...hammer]),
      ];
    }
    case "overloaded": {
      // Both arms round a stack of parcels that is too tall.
      return [
        ...arm(left, 170, 600, sleeve),
        ...arm(right, 342, 600, sleeve),
        path("M176 536 H336 V612 H176 Z", "#B07A45"),
        path("M246 536 H266 V612 H246 Z", "#E8D3A8"),
        path("M204 468 H308 V536 H204 Z", "#C99A5E"),
        path("M246 468 H266 V536 H246 Z", "#E8D3A8"),
        path("M228 436 H284 V468 H228 Z", "#B07A45"),
      ];
    }
    case "watching": {
      // A stop sign on a pole in the left hand, a look at the watch on the right wrist: held up until others answer.
      const sign = [
        line("M72 470 V330", "#8D6E63", 10),
        path("M44 250 H92 L120 278 V326 L92 354 H44 L16 326 V278 Z", "#C62828"),
        path("M34 296 H102 V310 H34 Z", WHITE),
      ];
      const watch = [circle(312, 560, 20, WHITE), line("M312 560 V546", INK, 5), line("M312 560 L322 566", INK, 5)];
      return [
        ...sign,
        ...arm(left, 72, 470, sleeve),
        ...(holding ? rightDown : [...arm(right, 318, 552, sleeve), ...watch]),
      ];
    }
    case "waiting":
      // The right hand raised beside the head: "I need you".
      return [
        ...arm(left, 256 - build.belly - 12, 640, sleeve),
        path(
          `M${right - 20} 490 C${right + 30} 470 ${right + 60} 430 ${right + 66} 392 L${right + 30} 384 ` +
            `C${right + 24} 420 ${right} 450 ${right - 40} 470 Z`,
          sleeve,
        ),
        circle(right + 50, 376, 26, FACE),
      ];
    case "thinking":
      return [
        ...arm(left, 256 - build.belly - 12, 640, sleeve),
        ...(holding ? rightDown : arm(right, 306, 452, sleeve)),
      ];
    case "done":
      return [...arm(left, 226, 600, sleeve), ...(holding ? rightDown : arm(right, 286, 600, sleeve))];
    default:
      return down;
  }
}

function legs(sitting: boolean, hem: number, trousers: string, boots: string): Shape[] {
  const leg = Math.round(hem * 0.7);
  if (sitting)
    return [
      path(
        `M${256 - leg - 20} 680 H${256 + leg + 20} V744 Q${256 + leg + 20} 760 ${256 + leg + 4} 760 H${256 - leg - 4} ` +
          `Q${256 - leg - 20} 760 ${256 - leg - 20} 744 Z`,
        trousers,
      ),
      path(`M${256 - leg - 30} 800 Q${256 - leg - 30} 756 ${256 - leg + 14} 756 H248 V800 Z`, boots),
      path(`M${256 + leg + 30} 800 Q${256 + leg + 30} 756 ${256 + leg - 14} 756 H264 V800 Z`, boots),
    ];
  return [
    path(`M${256 - leg} 680 H250 V804 H${256 - leg + 6} Z`, trousers),
    path(`M${256 + leg} 680 H262 V804 H${256 + leg - 6} Z`, trousers),
    path(`M${256 - leg - 22} 846 Q${256 - leg - 22} 800 ${256 - leg + 16} 800 H250 V846 Z`, boots),
    path(`M${256 + leg + 22} 846 Q${256 + leg + 22} 800 ${256 + leg - 16} 800 H262 V846 Z`, boots),
  ];
}

/** Only owned, versioned theme-layer URLs can become image references, even from malformed cached data. */
function assetLayer(theme: ThemeLook | undefined, slot: string, head = false): Shape | undefined {
  const href = theme?.assets?.[slot as keyof NonNullable<ThemeLook["assets"]>];
  if (
    !href ||
    !/^\/theme-assets\/[a-z](?:-?[a-z0-9])*\/heinzel-(?:hat-(?:young|grown|old)|outfit-(?:baby|young|grown|old))\.svg\?v=[a-f0-9]{16}$/.test(
      href,
    )
  )
    return;
  return { kind: "image", href, x: 0, y: head ? -240 : 0, width: 512, height: head ? 840 : 860 };
}

/** The face a state shows where it has no face of its own: the pose and the badge carry it. */
const FACE_OF: Partial<Record<HeinzelState, HeinzelState>> = {
  hammering: "idle",
  watching: "idle",
  paused: "idle",
  overloaded: "blocked",
  dozing: "asleep",
};

/** The states that leave the face to the mood; the others say something with it themselves. */
const SHOWS_MOOD: readonly HeinzelState[] = ["idle", "dozing", "working", "hammering", "waiting", "watching", "paused"];

/** The whole Heinzelmännchen on the 512 by 860 canvas, back to front; the top 512 square is its bust. */
export function heinzelShapes({
  age = "grown",
  beard,
  hat,
  hat_kind,
  hair,
  hair_style,
  shirt,
  pattern = "plain",
  trousers,
  boots,
  build = "regular",
  state: does = "idle",
  mood: feels,
  accessories,
  theme,
}: HeinzelLook = {}): Shape[] {
  const rests = does === "idle" || does === "dozing";
  const state = rests && feels === "asleep" ? "asleep" : does;
  const mood = feels !== "asleep" && SHOWS_MOOD.includes(state) ? feels : undefined;
  const snow = theme?.decorations?.includes("snow") ?? false;
  const worn = parseAccessories([...(accessories ?? []), ...(snow ? ["scarf"] : [])]);
  const holding = worn.includes("umbrella");
  const chin: Beard = age === "baby" ? "none" : (beard ?? BY_AGE[age].beard);
  const b = BY_BUILD[build];
  const colour = shirt ? SHIRTS[shirt] : (theme?.palette?.shirt ?? SHIRTS.green);
  const capColour = hat ? HATS[hat] : (theme?.palette?.hat ?? HATS.red);
  const [sl, sr] = [256 - b.shoulder, 256 + b.shoulder];
  const [bl, br, hl, hr] = [256 - b.belly, 256 + b.belly, 256 - b.hem, 256 + b.hem];
  const scale = 0.75;
  const face = FACE_OF[state] ?? state;
  const bow = state === "done" ? 18 : rests && mood === "down" ? 12 : 0;
  const outfit = assetLayer(theme, `outfit-${age}`);
  const hatAsset = assetLayer(theme, `hat-${age}`, true);
  return [
    ...legs(state === "asleep", b.hem, trousers ? CLOTHES[trousers] : TROUSERS, boots ? CLOTHES[boots] : BOOTS),
    path(
      `M${sl} 500 C${sl} 472 ${256 - b.shoulder * 0.5} 462 256 462 C${256 + b.shoulder * 0.5} 462 ${sr} 472 ${sr} 500 ` +
        `C${br} 560 ${br} 640 ${hr} 690 Q256 708 ${hl} 690 C${bl} 640 ${bl} 560 ${sl} 500 Z`,
      colour,
    ),
    ...patternOf(pattern, b, colour),
    path("M200 466 C216 506 296 506 312 466 C290 476 222 476 200 466 Z", mix(colour, 0.25)),
    path(`M${bl + 6} 622 H${br - 6} V648 H${bl + 6} Z`, BELT),
    path("M238 618 H274 V652 H238 Z M248 628 V642 H264 V628 Z", BUCKLE),
    ...(worn.includes("umbrella") ? [umbrella(age)] : []),
    ...(rests && mood
      ? moodArms(age, mood, mix(colour, -0.08), b, holding)
      : arms(state, mix(colour, -0.08), b, holding)),
    {
      kind: "group",
      transform: `matrix(${+(scale * b.head).toFixed(4)} 0 0 ${scale} ${+(256 - 256 * scale * b.head).toFixed(2)} ${
        350 - 236 * scale + bow
      })`,
      children: head(age, chin, capColour, face, worn, snow, { hat_kind, hair, hair_style }, hatAsset, mood),
    },
    ...(outfit ? [group(`translate(256 0) scale(${b.shoulder / 108} 1) translate(-256 0)`, [outfit])] : []),
    ...(worn.includes("scarf") ? [scarf(b, theme?.palette?.scarf)] : []),
    ...(rests && mood === "needs-help" ? lifebuoy(age) : signs(age, state)),
  ];
}

/** One shape as SVG markup, indented. */
export function svgShape(shape: Shape, indent = "  "): string {
  if (shape.kind === "image")
    return `${indent}<image href="${shape.href}" x="${shape.x}" y="${shape.y}" width="${shape.width}" height="${shape.height}"/>`;
  if (shape.kind === "group")
    return [
      `${indent}<g transform="${shape.transform}">`,
      ...shape.children.map((child) => svgShape(child, `${indent}  `)),
      `${indent}</g>`,
    ].join("\n");
  if (shape.kind === "circle")
    return `${indent}<circle cx="${shape.cx}" cy="${shape.cy}" r="${shape.r}" fill="${shape.fill}"/>`;
  const stroke = shape.stroke
    ? ` stroke="${shape.stroke}" stroke-width="${shape.width}" stroke-linecap="round" stroke-linejoin="round"`
    : "";
  return `${indent}<path d="${shape.d}" fill="${shape.fill}"${stroke}/>`;
}

const COMMENT = [
  "  <!-- Heinzelmännchen, an original drawing made by web/src/components/heinzel.ts (`make icons`); never an emoji",
  "       font's artwork. The favicon, the app icons, the theme's logo and the notifier's icon are made from it. -->",
];

function svg(viewBox: string, body: string[]): string {
  const open = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="${viewBox}" role="img" aria-label="Heinzelmännchen">`;
  return [open, ...COMMENT, ...body, "</svg>", ""].join("\n");
}

/** One Heinzelmännchen as an SVG file; with no look and the bust, the app's icon (heinzel.svg). */
export function heinzelSvg(look: HeinzelLook = {}, view: View = "bust", white = false): string {
  const box = viewBox(look.age, view, look.accessories);
  const [x, y, width, height] = box.split(" ");
  const backdrop = white ? [`  <rect x="${x}" y="${y}" width="${width}" height="${height}" fill="#ffffff"/>`] : [];
  return svg(box, [...backdrop, ...heinzelShapes(look).map((shape) => svgShape(shape))]);
}

/** The product's logo: a busy swarm walking together, mostly young and grown, with one baby and one old one. */
export const SWARM: { look: HeinzelLook; x: number; y: number; scale: number }[] = [
  { look: { age: "old", hat: "purple", shirt: "slate", build: "slim" }, x: 12, y: 40, scale: 0.4 },
  { look: { age: "young", hat: "teal", shirt: "rose", build: "slim" }, x: 296, y: 40, scale: 0.4 },
  { look: { age: "baby", shirt: "ochre" }, x: -14, y: 168, scale: 0.4 },
  { look: { age: "young", hat: "rust", shirt: "blue", state: "working" }, x: 322, y: 168, scale: 0.4 },
  { look: { age: "grown", hat: "red", shirt: "green" }, x: 140, y: 120, scale: 0.46 },
];

/** The desktop app's icon: three of them, the grown one in front of an old and a young one (owner decision). */
export const TRIO: { look: HeinzelLook; x: number; y: number; scale: number }[] = [
  { look: { age: "old", hat: "purple", shirt: "slate", build: "slim" }, x: -10, y: 10, scale: 0.5 },
  { look: { age: "young", hat: "teal", shirt: "rose", build: "slim" }, x: 266, y: 10, scale: 0.5 },
  { look: { age: "grown", hat: "red", shirt: "green" }, x: 114, y: 50, scale: 0.54 },
];

/** A group of them, back to front, as a 512 by 512 SVG file. */
function groupSvg(members: typeof SWARM): string {
  const body = members.flatMap(({ look, x, y, scale }) => [
    `  <g transform="translate(${x} ${y}) scale(${scale})">`,
    ...heinzelShapes(look)
      .filter((shape) => shape.part !== "badge")
      .map((shape) => svgShape(shape, "    ")),
    "  </g>",
  ]);
  return svg("0 0 512 512", body);
}

/** The swarm as an SVG file (heinzel-swarm.svg). */
export const heinzelSwarmSvg = (): string => groupSvg(SWARM);

/** The trio as an SVG file (desktop/assets/heinzel-trio.svg), drawn into the desktop app's heinzel.icns. */
export const heinzelTrioSvg = (): string => groupSvg(TRIO);

/** Four of them dancing in a ring while hz starts (loading-dance.svg): each bobs and sways a beat after the last. */
export const DANCERS: { look: HeinzelLook; angle: number }[] = [
  { look: { age: "grown", hat: "red", shirt: "green" }, angle: 270 },
  { look: { age: "young", hat: "teal", shirt: "rose", build: "slim" }, angle: 0 },
  { look: { age: "young", hat: "rust", shirt: "blue", state: "working" }, angle: 180 },
  { look: { age: "old", hat: "purple", shirt: "slate", build: "slim" }, angle: 90 },
];

/** The dance as an SVG file: pure SVG and CSS, a 1.2 s loop that stands still when the viewer prefers less motion. */
export function heinzelDanceSvg(): string {
  const scale = 0.2;
  const style = [
    "  <style>",
    "    .dancer { transform-box: fill-box; transform-origin: 50% 100%; }",
    "    @media (prefers-reduced-motion: no-preference) {",
    "      .dancer { animation: hz-dance 1.2s ease-in-out infinite; }",
    "      .d1 { animation-delay: -0.9s; } .d2 { animation-delay: -0.6s; } .d3 { animation-delay: -0.3s; }",
    "    }",
    "    @keyframes hz-dance {",
    "      0%, 100% { transform: translateY(0) rotate(-4deg); }",
    "      50% { transform: translateY(-16px) rotate(4deg); }",
    "    }",
    "  </style>",
  ];
  const body = DANCERS.flatMap(({ look, angle }, index) => {
    const x = 256 + 175 * Math.cos((angle * Math.PI) / 180) - 256 * scale;
    const y = 285 + 62 * Math.sin((angle * Math.PI) / 180) - 860 * scale;
    return [
      `  <g transform="translate(${Math.round(x)} ${Math.round(y)}) scale(${scale})">`,
      `    <g class="dancer d${index}">`,
      ...heinzelShapes(look)
        .filter((shape) => shape.part !== "badge")
        .map((shape) => svgShape(shape, "      ")),
      "    </g>",
      "  </g>",
    ];
  });
  return svg("0 0 512 360", [...style, ...body]);
}
