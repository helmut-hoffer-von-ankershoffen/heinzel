// Where the dots of a net stand: what is linked stands close, everything else apart. The same notes always give the
// same picture, and it is worked out at once, so nothing on the screen moves by itself.

export type Spot = { x: number; y: number };
type Line = { source: string; target: string };

const SPACE = 90;
const ROUNDS = 160;
/** Beyond that two dots don't push each other: else what has no link would stand far outside all others. */
const REACH = (SPACE * 3) ** 2;
const INWARD = 0.03;
/** How strongly a link holds: the leaves of one note stay apart. */
const PULL = 0.4;
/** The golden angle: a beginning in which no two dots stand on each other. */
const TURN = Math.PI * (3 - Math.sqrt(5));

/** `middle`: the one that stands in the middle, with the others around it. */
export function spots(ids: readonly string[], lines: readonly Line[], middle?: string): Map<string, Spot> {
  const at = ids.map((_, index) => {
    const far = SPACE * 0.6 * Math.sqrt(index + 0.5);
    return { x: far * Math.cos(index * TURN), y: far * Math.sin(index * TURN) };
  });
  const index = new Map(ids.map((id, position) => [id, position]));
  const pairs = lines.flatMap(({ source, target }): [Spot, Spot][] => {
    const [from, to] = [at[index.get(source) ?? -1], at[index.get(target) ?? -1]];
    return from && to && from !== to ? [[from, to]] : [];
  });
  const fixed = middle === undefined ? undefined : at[index.get(middle) ?? -1];
  if (fixed) fixed.x = fixed.y = 0;
  const push = at.map(() => ({ x: 0, y: 0 }));
  const pushOf = new Map(at.map((spot, position) => [spot, push[position] as Spot]));
  for (let round = 0; round < ROUNDS; round += 1) {
    for (const each of push) each.x = each.y = 0;
    at.forEach((one, first) => {
      const mine = push[first] as Spot;
      for (let second = first + 1; second < at.length; second += 1) {
        const other = at[second] as Spot;
        const [dx, dy] = [one.x - other.x, one.y - other.y];
        const square = Math.max(dx * dx + dy * dy, 1);
        if (square > REACH) continue;
        const force = (SPACE * SPACE) / square;
        const theirs = push[second] as Spot;
        mine.x += dx * force;
        mine.y += dy * force;
        theirs.x -= dx * force;
        theirs.y -= dy * force;
      }
      // Toward the middle, so that what has no link doesn't drift away.
      mine.x -= one.x * INWARD;
      mine.y -= one.y * INWARD;
    });
    for (const [from, to] of pairs) {
      const [dx, dy] = [to.x - from.x, to.y - from.y];
      const pull = (Math.hypot(dx, dy) / SPACE) * PULL;
      const [a, b] = [pushOf.get(from) as Spot, pushOf.get(to) as Spot];
      a.x += dx * pull;
      a.y += dy * pull;
      b.x -= dx * pull;
      b.y -= dy * pull;
    }
    // Large steps first, then ever smaller ones.
    const most = SPACE * (1 - round / ROUNDS);
    at.forEach((one, position) => {
      if (one === fixed) return;
      const { x, y } = push[position] as Spot;
      const long = Math.hypot(x, y) || 1;
      const step = Math.min(long, most) / long;
      one.x += x * step;
      one.y += y * step;
    });
  }
  return new Map(ids.map((id, position) => [id, at[position] as Spot]));
}

/** Room around the dots, in pixels of the screen: for half a name at the sides, one above, the buttons below. */
export const SIDE = 64;
const TOP = 42;
const BELOW = 112;
const NEAREST = 1.6;

const edges = (at: ReadonlyMap<string, Spot>) => {
  const [across, down] = [[...at.values()].map(({ x }) => x), [...at.values()].map(({ y }) => y)];
  return { left: Math.min(...across), right: Math.max(...across), top: Math.min(...down), bottom: Math.max(...down) };
};

/** The same picture drawn out to the shape of its box, up to twice as high or as wide: a phone's box is tall. */
export function filling(at: ReadonlyMap<string, Spot>, width: number, height: number): Map<string, Spot> {
  if (at.size < 2 || !width || !height) return new Map(at);
  const { left, right, top, bottom } = edges(at);
  const across = Math.max(width - 2 * SIDE, 40) / Math.max(right - left, 1);
  const down = Math.max(height - TOP - BELOW, 40) / Math.max(bottom - top, 1);
  const [x, y] = across > down ? [Math.min(across / down, 2), 1] : [1, Math.min(down / across, 2)];
  return new Map([...at].map(([id, spot]) => [id, { x: spot.x * x, y: spot.y * y }]));
}

/** Whether the straight way from one spot to the other runs through this box. */
export function through(from: Spot, to: Spot, [left, top, right, bottom]: readonly [number, number, number, number]) {
  let [begin, end] = [0, 1];
  for (const [start, way, low, high] of [
    [from.x, to.x - from.x, left, right],
    [from.y, to.y - from.y, top, bottom],
  ] as const) {
    if (way === 0) {
      if (start < low || start > high) return false;
      continue;
    }
    const [one, other] = [(low - start) / way, (high - start) / way];
    begin = Math.max(begin, Math.min(one, other));
    end = Math.min(end, Math.max(one, other));
  }
  return begin <= end;
}

/** Where to look from, and how closely, so that every dot stands in a box of this size with its name. */
export function viewOf(at: ReadonlyMap<string, Spot>, width: number, height: number): Spot & { zoom: number } {
  if (at.size === 0) return { x: width / 2, y: height / 2, zoom: 1 };
  const { left, right, top, bottom } = edges(at);
  const [wide, high] = [Math.max(width - 2 * SIDE, 40), Math.max(height - TOP - BELOW, 40)];
  const zoom = Math.min(NEAREST, wide / Math.max(right - left, 1), high / Math.max(bottom - top, 1));
  return {
    x: SIDE + wide / 2 - ((left + right) / 2) * zoom,
    y: TOP + high / 2 - ((top + bottom) / 2) * zoom,
    zoom,
  };
}

/** How far it is from a dot to the one next to it, for most of them: so large may a dot be drawn. */
export function between(at: ReadonlyMap<string, Spot>): number {
  const all = [...at.values()];
  const next = all.map((one) =>
    Math.min(
      ...all.map((other) => (other === one ? Number.POSITIVE_INFINITY : Math.hypot(one.x - other.x, one.y - other.y))),
    ),
  );
  return next.sort((a, b) => a - b)[Math.floor(next.length / 4)] ?? Number.POSITIVE_INFINITY;
}

/** The dot next to `from` in the direction of an arrow key, for those who go through the net by keyboard. */
export function nextSpot(at: ReadonlyMap<string, Spot>, from: string, key: string): string | null {
  const here = at.get(from);
  const way = { ArrowRight: [1, 0], ArrowLeft: [-1, 0], ArrowDown: [0, 1], ArrowUp: [0, -1] }[key];
  if (!here || !way) return null;
  let [best, least]: [string | null, number] = [null, Number.POSITIVE_INFINITY];
  for (const [id, { x, y }] of at) {
    if (id === from) continue;
    const [dx, dy] = [x - here.x, y - here.y];
    const along = dx * (way[0] ?? 0) + dy * (way[1] ?? 0);
    const aside = Math.abs(dx * (way[1] ?? 0)) + Math.abs(dy * (way[0] ?? 0));
    if (along <= 0 || aside > along * 2) continue;
    if (along + aside * 2 < least) [best, least] = [id, along + aside * 2];
  }
  return best;
}
