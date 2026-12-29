// Where a picture stands in its window, and how large: whole at first, never lost beside the edge.
export type Size = { width: number; height: number };
export type At = { scale: number; x: number; y: number };

/** So large at most, seen from its own size or, for a very large one, from all of it in the window. */
const MOST = 8;
/** What a browser still draws as one picture. */
const SIDE = 20_000;

const whole = (picture: Size, room: Size) =>
  Math.min(2, room.width / picture.width || 1, room.height / picture.height || 1);

function kept(at: At, picture: Size, room: Size): At {
  const place = (from: number, long: number, window: number) =>
    long <= window ? (window - long) / 2 : Math.min(0, Math.max(window - long, from));
  return {
    scale: at.scale,
    x: place(at.x, picture.width * at.scale, room.width),
    y: place(at.y, picture.height * at.scale, room.height),
  };
}

export const fitted = (picture: Size, room: Size): At =>
  kept({ scale: whole(picture, room), x: 0, y: 0 }, picture, room);

/** `by` times as large, and what is under `point` stays there. */
export function zoomed(at: At, by: number, point: { x: number; y: number }, picture: Size, room: Size): At {
  const least = whole(picture, room);
  const most = Math.max(least, Math.min(Math.max(1, least) * MOST, SIDE / Math.max(picture.width, picture.height)));
  const scale = Math.min(most, Math.max(least, at.scale * by));
  const grows = scale / at.scale;
  return kept({ scale, x: point.x - (point.x - at.x) * grows, y: point.y - (point.y - at.y) * grows }, picture, room);
}

export const moved = (at: At, by: { x: number; y: number }, picture: Size, room: Size): At =>
  kept({ ...at, x: at.x + by.x, y: at.y + by.y }, picture, room);
