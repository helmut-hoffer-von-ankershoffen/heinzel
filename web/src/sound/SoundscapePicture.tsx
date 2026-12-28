// The square picture before a soundscape's title, as large as an album's cover beside it. Drawn here and picked by the
// soundscape's name: a soundscape file has no field for one (ADR 0058), and nothing of a stream's host loads before
// Play. A name without a drawing of its own gets one for its kind, in colours its name picks. One unit is one pixel
// at the size it is shown, so what is drawn here is what can be made out there.
import { VolumeX } from "lucide-react";
import type { ReactNode } from "react";
import type { SchemaSoundscapeView } from "@/api/client";

const FIREPLACE = (
  <>
    <path fill="#8f3f2b" d="M0 0h40v40H0z" />
    <path fill="#f3dfc1" d="M2 4h36v5H2zM5 9h30v31H5z" />
    <path fill="#21140f" d="M9 40V21a11 8 0 0 1 22 0v19z" />
    <path
      fill="#f26a21"
      d="M21 14c.5 6 8 9 8 16 0 4.5-4 7-9 7s-9-2.5-9-7c0-4 3-5.5 3.5-10 2 1.2 3 2.8 3 4.5 2.5-2.5 4-6 3.5-10.5z"
    />
    <path fill="#ffd04a" d="M20.5 25c.3 3 4 4.5 4 8 0 2.5-2 4-4.5 4s-4.5-1.5-4.5-4c0-3 4-4 5-8z" />
    <path fill="#a8683a" d="M10 35.5h20V39H10z" />
  </>
);

const SNOW = (
  <>
    <path fill="#2f5f8f" d="M0 0h40v40H0z" />
    <path
      fill="none"
      stroke="#fff"
      strokeWidth="2"
      strokeLinecap="round"
      d="M17 4v18M9.2 8.5l15.6 9M24.8 8.5l-15.6 9M14.5 5.5l2.5 2 2.5-2M14.5 20.5l2.5-2 2.5 2"
    />
    <path fill="#8db9dc" d="M0 31c8-7 15-7 23-2s12 1 17-3v14H0z" />
    <path fill="#d5e8f6" d="M0 36c9-4 16-3 23-1s12 0 17-2v7H0z" />
    <circle cx="33" cy="8" r="2" fill="#fff" />
    <circle cx="31" cy="19" r="1.5" fill="#fff" />
    <circle cx="5" cy="21" r="1.5" fill="#fff" />
  </>
);

const RADIO = (
  <>
    <path fill="#24584a" d="M0 0h40v40H0z" />
    <path fill="none" stroke="#f3dfc1" strokeWidth="2" strokeLinecap="round" d="M11 14 28 5" />
    <circle cx="29" cy="4.5" r="2" fill="#f2994a" />
    <rect x="4" y="13" width="32" height="22" rx="3" fill="#f3dfc1" />
    <circle cx="14" cy="24" r="7" fill="#1c2f28" />
    <circle cx="14" cy="24" r="2.5" fill="#f2994a" />
    <path fill="#f2994a" d="M24 17h9v6h-9z" />
    <path fill="#1c2f28" d="M29 16h1.5v8H29z" />
    <circle cx="26" cy="29" r="2" fill="#1c2f28" />
    <circle cx="31.5" cy="29" r="2" fill="#1c2f28" />
  </>
);

const HEINZEL = (
  <>
    <path fill="#f0c987" d="M0 0h40v40H0z" />
    <path fill="#ffd45e" d="M9 22c-5-1.5-7.5 0-7 2s4 4 8 3.5zM31 22c5-1.5 7.5 0 7 2s-4 4-8 3.5z" />
    <path fill="#ffd45e" d="M9 18h22v8c0 6-5 9-11 9S9 32 9 26z" />
    <path fill="#9a4f22" d="M8.5 23c0 10 4.5 16 11.5 16s11.5-6 11.5-16c-2 4-6 5.5-11.5 5.5S10.5 27 8.5 23z" />
    <path fill="#d8322b" d="M7 21C9 12 14 3 24 1c5-1 8 2 7 6-1.5-2-3.5-2-5-.5 3 4 6 9 7 14.5-8-3.5-18-3.5-26 0z" />
    <circle cx="15.5" cy="23.5" r="1.8" fill="#3d2a16" />
    <circle cx="24.5" cy="23.5" r="1.8" fill="#3d2a16" />
    <circle cx="20" cy="27" r="2.5" fill="#f2994a" />
    <path fill="none" stroke="#ffe3c2" strokeWidth="1.8" strokeLinecap="round" d="M16.5 32q3.5 2.5 7 0" />
  </>
);

const TARGET = (
  <>
    <path fill="#24344f" d="M0 0h40v40H0z" />
    <circle cx="18.5" cy="21.5" r="15.5" fill="#e2402f" />
    <circle cx="18.5" cy="21.5" r="11" fill="#fff1dc" />
    <circle cx="18.5" cy="21.5" r="6.5" fill="#e2402f" />
    <path fill="none" stroke="#24344f" strokeWidth="2.5" strokeLinecap="round" d="M18.5 21.5 32 8" />
    <path fill="#ffc93c" d="m29 11 .5-5.5L34 1l1 4 4 1-4.5 4.5z" />
  </>
);

const SINGULARITY = (
  <>
    <path fill="#43286b" d="M0 0h40v40H0z" />
    <circle cx="20" cy="20" r="15" fill="#ff7a2b" />
    <circle cx="20" cy="20" r="12.5" fill="#ffd88a" />
    <circle cx="20" cy="20" r="10.5" fill="#0c0714" />
    <circle cx="5" cy="6" r="1.2" fill="#fff" />
    <circle cx="35" cy="33" r="1.2" fill="#fff" />
  </>
);

/** The drawing of a soundscape known by its whole name. */
const BY_NAME = new Map<string, ReactNode>([
  ["claude-fm", RADIO],
  ["focus", HEINZEL],
  ["hyper-focus", TARGET],
  ["singularity", SINGULARITY],
]);

/** The drawing of what is heard, whichever plugin's name stands before it: `acme-snow` is snow too. */
const BY_LAST_WORD = new Map<string, ReactNode>([
  ["fireplace", FIREPLACE],
  ["snow", SNOW],
]);

/** Ground, shape and accent of the drawings by kind. */
const COLOURS = [
  ["#24584a", "#f3dfc1", "#f2994a"],
  ["#2f5f8f", "#e4f0f8", "#ffc93c"],
  ["#8f3f2b", "#ffe3c2", "#ffb347"],
  ["#5b3f86", "#eadcf8", "#ff9d6e"],
  ["#7a5c1e", "#fff1cf", "#ffd04a"],
  ["#2b6f78", "#dcf3f1", "#ff9d6e"],
] as const;

/** A number from a name, the same on every visit. */
function sum(name: string): number {
  let total = 0;
  for (const letter of name) total = (total * 31 + (letter.codePointAt(0) ?? 0)) % 9973;
  return total;
}

/** The drawing for a kind: notes for tracks, a sending mast for a stream, the sun over water for layers of sound. */
function byKind({ name, tracks, stream }: SchemaSoundscapeView): ReactNode {
  const [ground, shape, accent] = COLOURS[sum(name) % COLOURS.length] ?? COLOURS[0];
  const line = { fill: "none", stroke: shape, strokeWidth: 3, strokeLinecap: "round" } as const;
  let drawing = (
    <>
      <circle cx="26" cy="13" r="7" fill={accent} />
      <path {...line} d="M4 25q4-4 8 0t8 0 8 0 8 0M4 33q4-4 8 0t8 0 8 0 8 0" />
    </>
  );
  if (tracks?.length)
    drawing = (
      <>
        <path fill={shape} d="M14 8l18-4v7l-18 4z" />
        <path {...line} strokeLinecap="butt" d="M15.5 10v20M30.5 7v19" />
        <circle cx="12" cy="30.5" r="5" fill={accent} />
        <circle cx="27" cy="26.5" r="5" fill={accent} />
      </>
    );
  else if (stream)
    drawing = (
      <>
        <path
          {...line}
          d="M13 22a9 9 0 0 1 0-13M27 22a9 9 0 0 0 0-13M7.5 27a16 16 0 0 1 0-23M32.5 27a16 16 0 0 0 0-23"
        />
        <path {...line} d="M20 17v18M14 35.5h12" />
        <circle cx="20" cy="15.5" r="4" fill={accent} />
      </>
    );
  return (
    <>
      <path fill={ground} d="M0 0h40v40H0z" />
      {drawing}
    </>
  );
}

/** A soundscape's picture; `off` has a muted speaker. Decoration only: the title beside it says what it is. */
export function SoundscapePicture({ soundscape }: Readonly<{ soundscape: SchemaSoundscapeView }>) {
  const { kind, name } = soundscape;
  if (kind === "off")
    return (
      <span
        aria-hidden
        data-picture="off"
        className="flex size-10 shrink-0 items-center justify-center bg-muted text-muted-foreground"
      >
        <VolumeX className="size-5" />
      </span>
    );
  const own = BY_NAME.get(name) ?? BY_LAST_WORD.get(name.split("-").at(-1) ?? "");
  return (
    <svg aria-hidden viewBox="0 0 40 40" data-picture={own ? "own" : "kind"} className="size-10 shrink-0">
      {own ?? byKind(soundscape)}
    </svg>
  );
}
