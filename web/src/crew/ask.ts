// How a page asks hz for an operation that is not in its branch's schema yet: the path is plain text
// here; every call still goes through the one client, with its sign-in and its errors.
import { api, unwrap } from "@/api/client";

type Answer = Promise<{ data?: unknown; error?: unknown; response: Response }>;
type Plain = {
  GET: (path: string, init: { params: { query: Record<string, unknown> } }) => Answer;
  POST: (path: string, init: { body: Record<string, unknown> }) => Answer;
};
const hz = api as unknown as Plain;

/** What only looks. */
export const look = <T>(name: string, query: Record<string, unknown> = {}): Promise<T> =>
  unwrap(
    hz.GET(`/heinzel/${name}`, { params: { query } }) as Promise<{ data?: T; error?: unknown; response: Response }>,
  );

/** What changes something. */
export const press = <T>(name: string, body: Record<string, unknown>): Promise<T> =>
  unwrap(hz.POST(`/heinzel/${name}`, { body }) as Promise<{ data?: T; error?: unknown; response: Response }>);
