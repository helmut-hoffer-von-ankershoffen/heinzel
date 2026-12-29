// The providers every screen needs, kept apart from the routes so tests can use them without the app shell.
import { MutationCache, QueryCache, QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { type ReactNode, useEffect } from "react";
import { ApiError, failedWorkspaceRead } from "@/api/client";
import { timedOut } from "@/api/deadline";
import { askAgainForThePlace } from "@/api/queries";
import { forgetRefused } from "@/api/standing";
import { followHeinzels } from "@/heinzel/changed";
import { newer } from "@/heinzel/news";
import { nativeWorkspaces } from "@/layout/titlebar";
import { followWhere } from "@/place/where";
import { splash, unreachableError } from "@/splash/store";

/** A call that couldn't reach hz makes the splash ask whether it is gone (and come back over the app if so). */
const suspect = (error: unknown) => {
  if (unreachableError(error)) splash.send({ type: "suspect" });
};

export function queryClient(): QueryClient {
  return new QueryClient({
    queryCache: new QueryCache({
      onError: (error, query) => {
        forgetRefused(error, query);
        suspect(error);
      },
    }),
    mutationCache: new MutationCache({ onError: suspect }),
    defaultOptions: {
      queries: {
        staleTime: 30_000,
        refetchOnWindowFocus: false,
        structuralSharing: newer(), // an answer from before a change is not taken for one from after it
        // A refused token won't get better by retrying.
        // Nor will a server that did not answer within the deadline.
        retry: (count, error) => !(timedOut(error) || (error instanceof ApiError && error.status < 500)) && count < 1,
      },
    },
  });
}

export function Providers({ client, children }: Readonly<{ client: QueryClient; children: ReactNode }>) {
  useEffect(() => followHeinzels(client), [client]);
  useEffect(() => {
    if (!nativeWorkspaces()) return;
    const restored = () => {
      void client.refetchQueries({
        type: "active",
        // The calendar and the views read with plain requests, which `failedWorkspaceRead` does not know.
        predicate: (query) =>
          query.state.status === "error" &&
          (["org", "view-data"].includes(String(query.queryKey[0])) || failedWorkspaceRead(query.state.error)),
      });
    };
    window.addEventListener("hz:workspace-restored", restored);
    return () => window.removeEventListener("hz:workspace-restored", restored);
  }, [client]);
  useEffect(() => {
    // hz heard another place, or none: the weather on screen, and what Settings say of it, are of the old one.
    const told = () => askAgainForThePlace(client);
    window.addEventListener("hz:place-told", told);
    const stop = followWhere();
    return () => {
      stop();
      window.removeEventListener("hz:place-told", told);
    };
  }, [client]);
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}
