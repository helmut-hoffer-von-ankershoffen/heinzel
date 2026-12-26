import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { HEARTBEAT } from "@/lib/refreshFeedback";
import {
  api,
  type SchemaDaemonStatus,
  type SchemaInstalled,
  type SchemaRestarted,
  type SchemaToggled,
  type SchemaUninstalled,
  unwrap,
} from "./client";
import { keys } from "./keys";
import { askDoctorAgain } from "./queries";

/** @deprecated use keys */
export const daemonStatusKey = keys.system.daemon.status;
export type DaemonAction = "install" | "uninstall" | "pause" | "resume" | "restart";

/** The daemon's current facts; refreshed after every confirmed change. */
export const useDaemonStatus = (enabled = true) =>
  useQuery({
    queryKey: keys.system.daemon.status,
    queryFn: ({ signal }) =>
      unwrap(api.GET("/system/daemon/status", { signal: AbortSignal.any([signal, AbortSignal.timeout(10_000)]) })),
    refetchInterval: 3000,
    meta: HEARTBEAT,
    enabled,
  });

/** Daemon controls; persistence installation/removal are called only after explicit Settings confirmation. */
export function useChangeDaemon() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async (
      action: DaemonAction,
    ): Promise<SchemaInstalled | SchemaUninstalled | SchemaToggled | SchemaRestarted> => {
      const signal = AbortSignal.timeout(30_000);
      switch (action) {
        case "install":
          return unwrap(api.POST("/system/daemon/install", { signal }));
        case "uninstall":
          return unwrap(api.POST("/system/daemon/uninstall", { signal }));
        case "pause":
          return unwrap(api.POST("/system/daemon/pause", { signal }));
        case "resume":
          return unwrap(api.POST("/system/daemon/resume", { signal }));
        case "restart":
          return unwrap(api.POST("/system/daemon/restart", { signal }));
      }
    },
    retry: false,
    onSuccess: async (answer) => {
      await client.cancelQueries({ queryKey: keys.system.daemon.status });
      if (answer !== null && typeof answer === "object" && "paused" in answer)
        client.setQueryData<SchemaDaemonStatus>(keys.system.daemon.status, (status) =>
          status ? { ...status, paused: answer.paused } : status,
        );
    },
    onSettled: async () => {
      askDoctorAgain(client);
      await Promise.all([
        client.invalidateQueries({ queryKey: keys.system.daemon.status, refetchType: "all" }),
        client.invalidateQueries({ queryKey: keys.ui.status, refetchType: "all" }),
      ]);
    },
  });
}
