// How new an answer of hz is. Every answer under `/api` carries the number of the last change that hz had told when it
// was read (`X-Heinzel-News`), and numbers only grow: so two answers can be told apart, however late one of them comes.
const HEADER = "X-Heinzel-News";

let numbers = new WeakMap<object, number>();
let least = 0;
let most = 0;

const isObject = (data: unknown): data is object => typeof data === "object" && data !== null;

/** Remember the number an answer came with, for all of it and for each part that a read may take out of it. */
export function numbered<T>(data: T, response: Response): T {
  const number = Number(response.headers?.get(HEADER));
  if (!(number > 0) || !isObject(data)) return data;
  for (const one of [data, ...Object.values(data)]) if (isObject(one)) numbers.set(one, number);
  least = least ? Math.min(least, number) : number;
  most = Math.max(most, number);
  return data;
}

/** The number of this answer; undefined when it has none, as one that was put together here. */
export const numberOf = (data: unknown): number | undefined => (isObject(data) ? numbers.get(data) : undefined);

/** This is at least as new as that. */
export function isAsNewAs(data: unknown, number: number): void {
  if (isObject(data)) numbers.set(data, Math.max(number, numbers.get(data) ?? 0));
}

/** The number of the oldest answer this page has, and of the newest; 0 before there is one. */
export const answers = () => ({ least, most });

/** The numbers begin anew: hz has lost its own, or somebody else is signed in here. */
export function forgetNumbers(): void {
  numbers = new WeakMap();
  least = 0;
  most = 0;
}
