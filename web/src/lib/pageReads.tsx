// Which reads are the page's own. What stands inside `PageReads` reads through a client of its own that shares every
// answer with the app's and marks its readers, so a pull asks for what the page shows and not for the chat, the
// navigation and the footer around it. No page and no plugin has to say anything.
import { type Query, QueryClient, QueryClientContext, useQueryClient } from "@tanstack/react-query";
import { type ReactNode, useMemo } from "react";

type Marked = { ofPage?: true };

export function PageReads({ children }: Readonly<{ children: ReactNode }>) {
  const app = useQueryClient();
  const page = useMemo(() => {
    const defaults = app.getDefaultOptions();
    const queries = { ...defaults.queries, ofPage: true } satisfies Marked;
    return new QueryClient({
      queryCache: app.getQueryCache(),
      mutationCache: app.getMutationCache(),
      defaultOptions: { ...defaults, queries },
    });
  }, [app]);
  // Not `QueryClientProvider`: the app's own already follows the window's focus and the network for these answers.
  return <QueryClientContext.Provider value={page}>{children}</QueryClientContext.Provider>;
}

/** Whether something on the page shows this answer now. A view's program is no answer: it has an address per version. */
export const readByPage = (query: Query): boolean =>
  query.queryKey[0] !== "view-factory" && query.observers.some(({ options }) => (options as Marked).ofPage === true);
