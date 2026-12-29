// One query per operation the screens read; TanStack Query caches them, so screens share what they fetched.
import { type QueryClient, queryOptions, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { layOver, takeIn } from "@/api/overlay";
import { forgetHearing } from "@/chat/voice/server";
import { heinzelChanged, tellOtherWindows } from "@/heinzel/changed";
import { usePress } from "@/heinzel/press";
import { isLocalServer } from "@/lib/browser";
import { type Phase, parsePhase } from "@/lib/operationRun";
import { tellTheApp } from "@/place/device";
import { splash, unreachableError } from "@/splash/store";
import { ApiError, api, authorityMiddleware, unwrap } from "./client";
import { keys } from "./keys";
import type { components } from "./schema";
import { stream } from "./stream";

/** Asked again every so many milliseconds while a screen shows it, and when the person comes back to its window. */
const again = (every: number | false) => ({ refetchInterval: every, ...(every ? { refetchOnWindowFocus: true } : {}) });
export const useDoctor = (every: number | false = false) =>
  useQuery({ queryKey: keys.system.doctor, queryFn: () => unwrap(api.GET("/system/doctor")), ...again(every) });

/** hz just saved what the doctor may have asked for: where its findings are shown it looks again; nobody waits for it. */
export const askDoctorAgain = (client: QueryClient) =>
  void client.invalidateQueries({ queryKey: keys.system.doctor, exact: true });
export const useConfig = () =>
  useQuery({ queryKey: keys.system.config.show, queryFn: () => unwrap(api.GET("/system/config/show")) });
/** How that list is read, everywhere the same way. */
export const sessionsOptions = queryOptions({
  queryKey: keys.heinzel.sessions,
  queryFn: () => unwrap(api.GET("/heinzel/sessions")),
  retry: false,
});
/** `hz heinzel sessions`: your durable Heinzels, newest first; the chat's header and default Heinzel read it. */
export const useHeinzelSessions = (
  enabled = true,
  pollMs: number | false | ((list: components["schemas"]["SessionList"] | undefined) => number) = false,
) =>
  useQuery({
    ...sessionsOptions,
    enabled,
    refetchInterval: typeof pollMs === "function" ? ({ state }) => pollMs(state.data) : pollMs,
  });
/** `hz heinzel level`: a Heinzel's level, AI provider and exact model, and what a turn would run on now (ADR 0158). */
export const useHeinzelLevel = (sessionId: string) =>
  useQuery({
    queryKey: keys.heinzel.level(sessionId),
    queryFn: () => unwrap(api.GET("/heinzel/level", { params: { query: { session_id: sessionId } } })),
    retry: false,
  });

/** What `hz heinzel set-level` changes; a field left out stays, an empty `provider` or `model` clears it. */
export type LevelChange = Pick<components["schemas"]["heinzel_set_level_Input"], "level" | "provider" | "model">;

/** `hz heinzel set-level`: only what it names is changed, on what stands then; every call is a new request id. */
export const useSetHeinzelLevel = (sessionId: string) => {
  const client = useQueryClient();
  const level = keys.heinzel.level(sessionId);
  return usePress<components["schemas"]["LevelView"], LevelChange>(
    sessionId,
    (change) => `level ${Object.keys(change).toSorted().join(" ")}`,
    {
      send: (change) => {
        const body = { session_id: sessionId, request_id: crypto.randomUUID(), ...change };
        const ask = () => api.POST("/heinzel/set-level", { body });
        // No answer may be a lost one: hz counts the same request once, however often it comes.
        return unwrap(ask().catch(ask));
      },
      shows: ({ level: next, provider, model }) =>
        layOver<components["schemas"]["LevelView"]>(client, level, (now) => ({
          ...now,
          level: next ?? now.level,
          provider: provider === undefined ? now.provider : provider || null,
          model: model === undefined ? now.model : model || null,
        })),
      takes: async (view) => {
        await takeIn(client, level, view);
        // Another AI has another room, and another one pays for the next question.
        void client.invalidateQueries({ queryKey: keys.heinzel.room.all(sessionId) });
        void heinzelChanged(client, [sessionId], [level]);
      },
      refused: () => client.invalidateQueries({ queryKey: keys.heinzel.level(sessionId) }),
    },
  );
};
/**
 * `hz heinzel data-rights`: what a Heinzel may read of your data, and what it asks you now (ADR 0193). A chat names its
 * `newest` message: with another one the open questions are others.
 */
export const useDataRights = (sessionId: string, newest = "") =>
  useQuery({
    queryKey: keys.heinzel.dataRights.at(sessionId, newest),
    queryFn: async () => {
      const rights = await unwrap(api.GET("/heinzel/data-rights", { params: { query: { session_id: sessionId } } }));
      if (rights.session_id !== sessionId) throw new Error("These answers belong to another Heinzel.");
      return rights;
    },
    // The closed lines stay while the next message is on its way; a question shows only when it is read anew.
    placeholderData: (before) => (before?.session_id === sessionId ? { ...before, questions: [] } : undefined),
    retry: false,
  });
export type DataAnswer = components["schemas"]["heinzel_answer_data_question_Input"]["answer"];
/** Your press on a question's card; the answer names the message that goes on with it, once the last one is given. */
export const useAnswerDataQuestion = (sessionId: string) => {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ question, answer }: { question: string; answer: DataAnswer }) =>
      unwrap(api.POST("/heinzel/answer-data-question", { body: { session_id: sessionId, question, answer } })),
    onSettled: () => {
      tellOtherWindows([sessionId]);
      return client.invalidateQueries({ queryKey: keys.heinzel.dataRights.all(sessionId) });
    },
  });
};
/** `hz heinzel web-searches`: what its answers searched the web for, and the search that waits for you (ADR 0213). */
export const useWebSearches = (sessionId: string, newest = "") =>
  useQuery({
    queryKey: keys.heinzel.webSearches.at(sessionId, newest),
    queryFn: async () => {
      const found = await unwrap(api.GET("/heinzel/web-searches", { params: { query: { session_id: sessionId } } }));
      if (found.session_id !== sessionId) throw new Error("These searches belong to another Heinzel.");
      return found;
    },
    // The lines under the answers stay while the next message is on its way; a question shows only when it is new.
    placeholderData: (before) => (before?.session_id === sessionId ? { ...before, question: null } : undefined),
    retry: false,
  });
export type SearchAnswer = components["schemas"]["heinzel_answer_web_search_Input"]["answer"];
/** Your press on the card of a search; the answer names the message that goes on with it. */
export const useAnswerWebSearch = (sessionId: string) => {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ question, answer }: { question: string; answer: SearchAnswer }) =>
      unwrap(api.POST("/heinzel/answer-web-search", { body: { session_id: sessionId, question, answer } })),
    onSettled: () => client.invalidateQueries({ queryKey: keys.heinzel.webSearches.all(sessionId) }),
  });
};
/** `hz heinzel web-search-standing`: who searches the web for your Heinzels, and what is left this month (ADR 0226). */
export const useWebSearchStanding = (enabled = true) =>
  useQuery({
    queryKey: keys.heinzel.webSearchStanding,
    enabled,
    queryFn: () => unwrap(api.GET("/heinzel/web-search-standing")),
    retry: false,
  });
/** Give the search service the typed key, or with null take it away: a strict JSON body, never a query or URL. */
export const useWebSearchKey = () => {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (value: string | null) =>
      unwrap(
        value === null
          ? api.POST("/heinzel/remove-web-search-key", { body: {} })
          : api.POST("/heinzel/set-web-search-key", { body: { value } }),
      ),
    onSuccess: (standing) => client.setQueryData(keys.heinzel.webSearchStanding, standing),
    onSettled: () => askDoctorAgain(client),
  });
};
/** One paid search with fixed words, to see whether the kept key works (ADR 0226); only a press makes it. */
export const useTryWebSearchKey = () => {
  const client = useQueryClient();
  return useMutation({
    mutationFn: () => unwrap(api.POST("/heinzel/try-web-search-key", { body: {} })),
    onSettled: () => client.invalidateQueries({ queryKey: keys.heinzel.webSearchStanding }),
  });
};
/** `hz heinzel take-back-data`: it ends for an answer that is being written, too. */
export const useTakeBackData = (sessionId: string) => {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (kind: components["schemas"]["DataRight"]["kind"]) =>
      unwrap(api.POST("/heinzel/take-back-data", { body: { session_id: sessionId, kind } })),
    onSettled: () => {
      tellOtherWindows([sessionId]);
      return client.invalidateQueries({ queryKey: keys.heinzel.dataRights.all(sessionId) });
    },
  });
};
/** Whether the Heinzelmännchen play along: `hz system config set playful false` (Settings → General) turns them off. */
export function usePlayful(): boolean {
  const config = useConfig();
  const value = config.data?.settings.find((s) => s.section === "hz" && s.key === "playful")?.value;
  return config.data !== undefined && value !== false;
}
export const useProfile = (every: number | false = false) =>
  useQuery({ queryKey: keys.org.show, queryFn: () => unwrap(api.GET("/org/show")), ...again(every) });
export const useTeam = (enabled = true) =>
  useQuery({ queryKey: keys.team.show, queryFn: () => unwrap(api.GET("/team/show")), enabled });
/** `hz heinzel list`: your Heinzelmännchen, one per contract; the sidebar and search read the same list. */
export const useHeinzelmaennchen = () =>
  useQuery({ queryKey: keys.heinzel.list, queryFn: () => unwrap(api.GET("/heinzel/list")) });
export const useContracts = () =>
  useQuery({ queryKey: keys.heinzel.list, queryFn: () => unwrap(api.GET("/heinzel/list")) });
/** Whether "Suggest a change" can be sent, where it goes, and else who could take it. */
export const usePointAnswer = () =>
  useQuery({
    queryKey: keys.suggest.ready,
    queryFn: () => unwrap(api.GET("/suggest/ready")),
    staleTime: 60_000,
    retry: false,
  });
/** What was suggested from this computer and how each one stands in the tracker now; asked again while it is open. */
export const useSuggestions = () =>
  useQuery({
    queryKey: keys.suggest.list,
    queryFn: () => unwrap(api.GET("/suggest/list")),
    refetchInterval: 60_000,
  });
export const useGraph = () =>
  useQuery({ queryKey: keys.heinzel.graph, queryFn: () => unwrap(api.GET("/heinzel/graph")) });
export const useContract = (name: string) =>
  useQuery({
    queryKey: keys.heinzel.show(name),
    queryFn: () => unwrap(api.GET("/heinzel/show", { params: { query: { name } } })),
  });
export const usePlaybooks = () =>
  useQuery({ queryKey: keys.heinzel.playbooks, queryFn: () => unwrap(api.GET("/heinzel/playbooks")) });
/** Discovery reads your systems through bound capabilities; it runs when asked, not on every visit. */
export const useDiscover = (enabled: boolean) =>
  useQuery({ queryKey: keys.heinzel.discover, queryFn: () => unwrap(api.GET("/heinzel/discover")), enabled });
export const useJobs = () =>
  useQuery({ queryKey: keys.system.daemon.jobs, queryFn: () => unwrap(api.GET("/system/daemon/jobs")) });

/** Installed providers own their settings and sidebar entries; an absent provider contributes no navigation. */
export const useNavigation = () =>
  useQuery({
    queryKey: keys.ui.navigation,
    queryFn: () => unwrap(api.GET("/system/ui/navigation")),
    refetchOnWindowFocus: true,
  });

/**
 * How many things wait behind the sidebar entries that count them, from what the plugins keep. Asked only when an entry
 * declares a number; each asking runs the plugins' own small counts, so a minute apart is enough, and a write in a
 * plugin's view asks again at once.
 */
export const useWaiting = (counted: boolean) =>
  useQuery({
    queryKey: keys.ui.waiting,
    queryFn: () => unwrap(api.GET("/system/ui/waiting")),
    enabled: counted,
    refetchInterval: 60_000,
    refetchOnWindowFocus: true,
    retry: false,
  });

/** Expert mode and every operation's audience: which screens the navigation lists (ADR 0041). */
/**
 * Expert mode as the server has it; `cachedOnly` reads only what another view already loaded. Without it the client's
 * own default decides whether to fetch (a fixture client that fetches nothing stays that way).
 */
export const useExpert = (cachedOnly = false) =>
  useQuery({
    queryKey: keys.system.expert,
    queryFn: () => unwrap(api.GET("/system/expert")),
    ...(cachedOnly ? { enabled: false } : {}),
  });
/** `hz system expert on` or `off`, the operations the CLI runs; the answer is the mode in effect. */
export const useSetExpert = () => {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (on: boolean) => unwrap(on ? api.POST("/system/expert/on") : api.POST("/system/expert/off")),
    onSuccess: (mode) => {
      client.setQueryData(keys.system.expert, mode);
      void client.invalidateQueries({ queryKey: keys.system.config.show });
    },
  });
};

export const useAsk = () =>
  useMutation({
    mutationFn: (variables: { prompt: string; budget?: number }) =>
      unwrap(
        api.POST("/system/runner/ask", {
          params: { query: { prompt: variables.prompt, budget_usd: variables.budget ?? null } },
        }),
      ),
  });

/** `hz system config set|unset` in the user's configuration; the settings dialog refreshes from the answer. */
/** A setting's current value from `hz system config show`, as text; "" when unset. */
export function useSetting(section: string, key: string): string {
  const config = useConfig();
  const value = config.data?.settings.find((setting) => setting.section === section && setting.key === key)?.value;
  return typeof value === "string" ? value : "";
}

export const useSetSetting = () => {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (variables: { key: string; value: string | null }) =>
      variables.value === null
        ? unwrap(api.POST("/system/config/unset", { params: { query: { key: variables.key, scope: "user" } } }))
        : unwrap(
            api.POST("/system/config/set", {
              params: { query: { key: variables.key, value: variables.value, scope: "user" } },
            }),
          ),
    onSettled: async (_data, _error, variables) => {
      askDoctorAgain(client);
      // Another model, or more of the talk that goes along: the next question has another room and another price.
      if (/^(heinzel|ai)\./.test(variables.key)) void client.invalidateQueries({ queryKey: keys.heinzel.roomAll });
      // The microphone goes from the open chats, or comes back.
      if (variables.key === "hz.heinzel_voice") forgetHearing();
      await Promise.all([
        client.invalidateQueries({ queryKey: keys.system.config.show }),
        ...(variables.key.startsWith("org.") ? [client.invalidateQueries({ queryKey: keys.org.show })] : []),
        // Another tracker chosen, or switched on or off: "Suggest a change" follows without waiting for the next look.
        ...(variables.key.startsWith("suggest.") || variables.key === "hz.point_at_it"
          ? [keys.suggest.ready, keys.suggest.list].map((queryKey) => client.invalidateQueries({ queryKey }))
          : []),
        // A limit raised: the Heinzel that had reached it can be spoken to at once.
        ...(variables.key.startsWith("heinzel.") ? [client.invalidateQueries({ queryKey: keys.heinzel.levels })] : []),
      ]);
    },
  });
};

/** `hz system config set-many`: every change waiting for a restart, validated together and written in one save. */
export const useSetSettings = () => {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (variables: { assign: string[]; unset: string[] }) =>
      unwrap(api.POST("/system/config/set-many", { params: { query: { ...variables, scope: "user" } } })),
    onSettled: async (_data, _error, variables) => {
      askDoctorAgain(client);
      await Promise.all([
        client.invalidateQueries({ queryKey: keys.system.config.show }),
        ...([...variables.assign, ...variables.unset].some((change) => change.startsWith("org."))
          ? [client.invalidateQueries({ queryKey: keys.org.show })]
          : []),
      ]);
    },
  });
};

/** `hz system config reveal <scope>`: the file manager on the hz machine opens at that configuration file. */
export const useRevealConfig = () =>
  useMutation({
    mutationFn: (scope: "site" | "user" | "project") =>
      unwrap(api.POST("/system/config/reveal", { params: { query: { scope } } })),
  });

/** `hz system changelog news`: what is new for a person, for this version and the ones before it, or in newer releases. */
export const useNews = (newer: boolean) =>
  useQuery({
    queryKey: keys.system.news(newer),
    queryFn: () => unwrap(api.GET("/system/changelog/news", { params: { query: { newer } } })),
    staleTime: 60 * 60 * 1000,
  });

/** `hz system changelog`: every change as Markdown, or with `newer` of each newer release. Large: read on demand. */
export const useChangelog = (newer: boolean) =>
  useQuery({
    queryKey: keys.system.changelog(newer),
    queryFn: () => unwrap(api.GET("/system/changelog", { params: { query: { newer } } })),
    staleTime: 60 * 60 * 1000,
  });

/** `hz system changelog released`: the publication time or the date recorded in the changelog. */
export const useReleased = (version: string) =>
  useQuery({
    queryKey: keys.system.released(version),
    queryFn: () => unwrap(api.GET("/system/changelog/released")),
    staleTime: 60 * 60 * 1000,
  });

export const useWorkspaceVersion = (enabled: boolean) =>
  useQuery({
    queryKey: keys["workspace-version"],
    queryFn: () => unwrap(api.GET("/workspace-version")),
    enabled,
    retry: false,
  });

export const useInfo = () =>
  useQuery({ queryKey: keys.system.info, queryFn: () => unwrap(api.GET("/system/info")), staleTime: 10 * 60 * 1000 });

/** `hz system theme list`: every theme the plugins offer, the selected one first in effect (ADR 0044). */
export const useThemes = () =>
  useQuery({ queryKey: keys.system.theme.list, queryFn: () => unwrap(api.GET("/system/theme/list")) });

/** `hz system theme signals`: the daypart and the weather the theme's variants follow, asked again every minute. */
export const useThemeSignals = () =>
  useQuery({
    queryKey: keys.system.theme.signals,
    queryFn: () => unwrap(api.GET("/system/theme/signals")),
    refetchInterval: (query) => (query.state.data?.refresh ?? 60) * 1000,
  });

/** `hz system theme use <name>`; the app applies it as soon as the list is read again. */
export const useSetTheme = () => {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (name: string) => unwrap(api.POST("/system/theme/use", { params: { query: { name } } })),
    onSettled: () => client.invalidateQueries({ queryKey: keys.system.theme.list }),
  });
};

/** `hz ai access list`: every AI access option, its status and the one in use (ADR 0057). */
export const useAiAccess = (enabled = true) =>
  useQuery({ queryKey: keys.ai.access.list, queryFn: () => unwrap(api.GET("/ai/access/list")), enabled });

/** `hz ai on-this-mac`: which model makes headings and topics, or why none does (ADR 0235). Asked anew when the switch
 *  `on` changes, and every second while a download runs. */
export const useOnThisMac = (on: boolean) =>
  useQuery({
    queryKey: keys.ai.onThisMac(on),
    queryFn: () => unwrap(api.GET("/ai/on-this-mac")),
    refetchInterval: ({ state }) =>
      ["fetching", "waiting", "checking"].includes(state.data?.open?.stage ?? "") ? 1000 : false,
  });
const useChangeModel = <T>(change: (value: T) => Promise<components["schemas"]["OnThisMac"]>) => {
  const client = useQueryClient();
  return useMutation({
    mutationFn: change,
    onSuccess: (now) => client.setQueriesData({ queryKey: keys.ai.onThisMacAll }, now),
  });
};
/** Begin the download of the small open model; `metered` is the person's yes to a phone's connection too. */
export const useFetchModel = () =>
  useChangeModel((metered: boolean) => unwrap(api.POST("/ai/fetch-model", { params: { query: { metered } } })));
/** `hz ai remove-model`: stop its download, or give its space back. */
export const useRemoveModel = () => useChangeModel<void>(() => unwrap(api.POST("/ai/remove-model")));

/** hz has another place than before, or none (ADR 0251): the weather on screen is of the old one. */
export const askAgainForThePlace = (client: QueryClient) => {
  for (const queryKey of [keys.system.place, keys.ui.status, keys.ui.widgets, keys["view-data"].all])
    void client.invalidateQueries({ queryKey });
};
/** `hz system place show`: where this device is and where the workspace runs, with both clocks. */
export const usePlaces = (enabled = true) =>
  useQuery({
    enabled,
    queryKey: keys.system.place,
    queryFn: () => unwrap(api.GET("/system/place/show")),
    staleTime: 0,
  });
type PlaceChange =
  | { what: "switch"; know?: boolean; jobs?: boolean; device?: string }
  | { what: "forget"; device?: string }
  | { what: "tell-others"; tell: boolean };
/** Change a switch, or forget a place, at once. */
export const useChangePlaces = () => {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (change: PlaceChange) => {
      if (change.what === "forget")
        return unwrap(api.POST("/system/place/forget", { body: { device: change.device ?? null } }));
      if (change.what === "tell-others")
        return unwrap(api.POST("/system/place/tell-others", { body: { tell: change.tell } }));
      const { know = null, jobs = null, device = null } = change;
      return unwrap(api.POST("/system/place/switch", { body: { know, jobs, device } }));
    },
    onSuccess: (now) => {
      client.setQueryData(keys.system.place, now);
      askAgainForThePlace(client);
      tellTheApp();
    },
  });
};

/** `hz system place look-up`: the town just set by hand, asked online where hz's list doesn't have it (5 s at most). */
export const useLookUpTown = () => {
  const client = useQueryClient();
  return useMutation({
    mutationFn: () => unwrap(api.POST("/system/place/look-up")),
    onSuccess: (now) => {
      client.setQueryData(keys.system.place, now);
      askAgainForThePlace(client);
    },
  });
};

/** `hz ai access use <name>`: the one choice, like the theme; it binds the runner the option names too. */
export const useSetAiAccess = () => {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (name: string) => unwrap(api.POST("/ai/access/use", { params: { query: { name } } })),
    onSettled: () => {
      // Every Heinzel that has no AI of its own runs on it.
      void client.invalidateQueries({ queryKey: keys.heinzel.levels });
      void client.invalidateQueries({ queryKey: keys.heinzel.roomAll });
      askDoctorAgain(client);
      return client.invalidateQueries({ queryKey: keys.ai.access.list });
    },
  });
};

/** `hz ai access test --name <name>`: one cheap live check, only when asked; it may cost a little. */
export const useTestAiAccess = () => {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (name: string) => unwrap(api.POST("/ai/access/test", { params: { query: { name } } })),
    onSettled: () => client.invalidateQueries({ queryKey: keys.ai.access.list }),
  });
};
/** `hz ai access test --all --name <name>`: one tiny request per model of a plugin, only when asked; the ones that don't
 * answer come back marked unavailable in the listing. Streamed, so `onStep` hears each model as it is asked, e.g.
 * `Testing acme-fast (2/12)`; the server refuses a second run while one is going on. */
export const useTestAllAiModels = (onStep: (step: string) => void) => {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (name: string) =>
      stream<components["schemas"]["AccessTestReport"]>("/ai/access/test", { name, all: true }, (event) => {
        if (event.event === "task" && typeof event.data.text === "string") onStep(event.data.text);
      }),
    onSettled: () => client.invalidateQueries({ queryKey: keys.ai.access.list }),
  });
};
/** Whether a Model API key is kept in the credentials store; never the key. */
export const useAiKey = () =>
  useQuery({ queryKey: keys.ai.access.key, queryFn: () => unwrap(api.GET("/ai/access/key")) });

/** Keep the typed key of the Model API, or of a plugin's `option`: a strict JSON body, never a query or URL. */
export const useSetAiKey = (option?: string) => {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (value: string) =>
      unwrap(
        option
          ? api.POST("/ai/access/set-plugin-key", { body: { option, value } })
          : api.POST("/ai/access/set-key", { body: { value } }),
      ),
    onSettled: () => {
      askDoctorAgain(client);
      return client.invalidateQueries({ queryKey: keys.ai.access.all });
    },
  });
};

/** Remove the key of the Model API, or of a plugin's `option`, from the credentials store. */
export const useRemoveAiKey = (option?: string) => {
  const client = useQueryClient();
  return useMutation({
    mutationFn: () =>
      unwrap(
        option ? api.POST("/ai/access/remove-plugin-key", { body: { option } }) : api.POST("/ai/access/remove-key"),
      ),
    onSettled: () => {
      askDoctorAgain(client);
      return client.invalidateQueries({ queryKey: keys.ai.access.all });
    },
  });
};

/** `hz system notify list`: the latest notices, newest first as the store keeps them (ADR 0043). */
export const useNotices = () =>
  useQuery({
    queryKey: keys.system.notify.list,
    queryFn: () => unwrap(api.GET("/system/notify/list", { params: { query: { limit: 200 } } })),
    refetchInterval: 30_000,
  });

/** `hz system notify test`: an urgent test notice the open app or the daemon pops up. */
export const useTestNotice = () => {
  const client = useQueryClient();
  return useMutation({
    // A remote browser tests its own notifications, not the server's desktop.
    mutationFn: () => unwrap(api.POST("/system/notify/test", { params: { query: { native: isLocalServer() } } })),
    onSettled: () => client.invalidateQueries({ queryKey: keys.system.notify.list }),
  });
};

/** `hz system notify settings`: System Settings > Notifications opens on the machine hz runs on. */
export const useOpenNotificationSettings = () =>
  useMutation({ mutationFn: () => unwrap(api.POST("/system/notify/settings")) });

/** `hz system capability list`: which adapter serves which capability (`[capabilities]`), for the Connectors page. */
export const useCapabilities = () =>
  useQuery({ queryKey: keys.system.capability.list, queryFn: () => unwrap(api.GET("/system/capability/list")) });

/** Offline connector sign-in status from the connector's own checks. */
export const useConnectorReport = (enabled: boolean) =>
  useQuery({
    queryKey: keys.system.connector.list,
    queryFn: ({ signal }) => unwrap(api.GET("/system/connector/list", { signal })),
    enabled,
  });

const SIGN_IN_ENDED = new Set(["succeeded", "failed", "cancelled", "timed-out"]);

/** The server no longer knows this flow, for example because hz restarted. */
export const signInFlowMissing = (error: unknown): boolean => error instanceof ApiError && error.status === 400;

/** `hz system connector access`: which permissions a connector holds, needs or can ask for. */
export const useConnectorAccess = (name: string | null, epoch: number, live = false, account = "") =>
  useQuery({
    queryKey: keys.system.connector.access(name, epoch, live, account),
    queryFn: ({ signal }) =>
      unwrap(
        api.GET("/system/connector/access", {
          params: { query: { name: name ?? "", ...(live && { live }), ...(account && { account }) } },
          middleware: authorityMiddleware(epoch),
          signal,
        }),
      ),
    enabled: Boolean(name),
    retry: false,
  });

/** `hz system connector flow`: a running sign-in, polled every second and a half until it ends. */
export const useSignInFlow = (flow: string | null, epoch: number) =>
  useQuery({
    queryKey: keys.system.connector.flow(flow, epoch),
    queryFn: ({ signal }) =>
      unwrap(
        api.GET("/system/connector/flow", {
          params: { query: { flow: flow ?? "" } },
          middleware: authorityMiddleware(epoch),
          signal,
        }),
      ),
    enabled: Boolean(flow),
    refetchInterval: (query) =>
      signInFlowMissing(query.state.error) || (query.state.data && SIGN_IN_ENDED.has(query.state.data.state))
        ? false
        : 1500,
    retry: false,
  });

/** `hz system plugin list` and `search`: what's installed, and what can be. */
export const usePlugins = () =>
  useQuery({
    queryKey: keys.system.plugin.list,
    queryFn: ({ signal }) => unwrap(api.GET("/system/plugin/list", { params: { query: { fresh: true } }, signal })),
  });
/** Plugins changed on this machine since this server started, however they changed (the CLI, another window). */
export const usePluginsPending = () =>
  useQuery({
    queryKey: keys.system.plugin.pending,
    queryFn: ({ signal }) => unwrap(api.GET("/system/plugin/pending", { signal })),
    // In-process on the server, so cheap; still no poll of a hidden page (the default), a slow one while it is shown,
    // and a check when the window gets focus or becomes visible again.
    refetchInterval: 5 * 60_000,
    refetchIntervalInBackground: false,
    refetchOnWindowFocus: true,
    staleTime: 30_000,
    retry: false,
  });
export const usePluginSearch = (text: string) =>
  useQuery({
    queryKey: keys.system.plugin.search.text(text),
    queryFn: ({ signal }) =>
      unwrap(api.GET("/system/plugin/search", { params: { query: { text: text || undefined } }, signal })),
    // The server keeps its answer for a minute too; within it a tab switch shows the kept list, then revalidates.
    staleTime: 60_000,
  });

/** `hz system plugin search --refresh`: asks GitHub again, past the minute the server keeps its answer, and shows it. */
export const useRefreshPluginSearch = () => {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (text: string) =>
      unwrap(api.GET("/system/plugin/search", { params: { query: { text: text || undefined, refresh: true } } })),
    onSuccess: (found, text) => client.setQueryData(keys.system.plugin.search.text(text), found),
  });
};
/** Fetch inert public media for an opened plugin gallery. */
export const usePluginShowcase = (spec: string) =>
  useQuery({
    queryKey: keys.system.plugin.showcase(spec),
    queryFn: ({ signal }) => unwrap(api.GET("/system/plugin/showcase", { params: { query: { spec } }, signal })),
    staleTime: 5 * 60 * 1000,
    retry: false,
  });

/** `hz system plugin add` without `confirm`: what a spec would install (source, version, publisher), installing nothing. */
export const usePluginPreview = () =>
  useMutation({
    mutationFn: (spec: string) => unwrap(api.POST("/system/plugin/add", { params: { query: { spec } } })),
  });

/** Poll only while a confirmed install is active; the server receipt is authoritative across reloads. */
export const usePluginOperation = (operationId: string | null) =>
  useQuery({
    queryKey: keys.system.plugin.operation(operationId),
    queryFn: ({ signal }) =>
      unwrap(api.GET("/system/plugin/operation", { params: { query: { operation_id: operationId ?? "" } }, signal })),
    enabled: Boolean(operationId),
    refetchInterval: (query) => (query.state.data?.status === "running" ? 1000 : false),
    retry: false,
  });

export const readPluginOperation = async (operationId: string, signal?: AbortSignal) =>
  unwrap(api.GET("/system/plugin/operation", { params: { query: { operation_id: operationId } }, signal }));

export type PluginChangeRequest = (
  | { add: string; operationId: string }
  | { remove: string }
  | { enable: string }
  | { disable: string }
) & { signal?: AbortSignal; onProgress?: (text: string) => void; onPhase?: (phase: Phase) => void };

/** @deprecated use keys */
export const pluginChangeKey = keys.system.plugin.change;

/** `hz system plugin add --confirm|remove|enable|disable`: changes what code runs, so the UI asks first (ADR 0047). */
export const useChangePlugin = () => {
  const client = useQueryClient();
  return useMutation({
    mutationKey: keys.system.plugin.change,
    mutationFn: (variables: PluginChangeRequest) => {
      if ("add" in variables) {
        // The requirement the preview answered, pinned to what was shown, so the dialog's version is the one installed.
        // Installing rebuilds the uv tool environment and can take minutes. The authenticated operation stream sends
        // its task event immediately, keeps quiet work alive across proxies, and returns the same result or error.
        return stream<components["schemas"]["PluginChange"]>(
          "/system/plugin/add",
          { spec: variables.add, confirm: true, operation_id: variables.operationId },
          (event) => {
            if (event.event === "task" && typeof event.data.text === "string") variables.onProgress?.(event.data.text);
            const phase = event.event === "phase" ? parsePhase(event.data) : null;
            if (phase) variables.onPhase?.(phase);
          },
          variables.signal,
        );
      }
      if ("remove" in variables) {
        // Removal also rebuilds the tool and can outlast a normal request or a proxy's quiet-work timeout.
        return stream<components["schemas"]["PluginChange"]>(
          "/system/plugin/remove",
          { distribution: variables.remove },
          (event) => {
            if (event.event === "task" && typeof event.data.text === "string") variables.onProgress?.(event.data.text);
          },
          variables.signal,
        );
      }
      if ("enable" in variables) {
        return unwrap(
          api.POST("/system/plugin/enable", {
            params: { query: { distribution: variables.enable } },
            signal: variables.signal,
          }),
        );
      }
      return unwrap(
        api.POST("/system/plugin/disable", {
          params: { query: { distribution: variables.disable } },
          signal: variables.signal,
        }),
      );
    },
    onSuccess: async (answer) => {
      if (answer.operation_id && answer.candidate) {
        client.setQueryData(keys.system.plugin.operation(answer.operation_id), {
          operation_id: answer.operation_id,
          status: answer.done ? "completed" : "unknown",
          candidate: answer.candidate,
          result: answer,
        });
      }
      if (!answer.done) return;
      // A query started before the installation must not replace its authoritative after-state.
      await client.cancelQueries({ queryKey: keys.system.plugin.all });
      client.setQueryData(keys.system.plugin.list, answer.plugins);
      const installed = new Set(answer.plugins.map((plugin) => pluginIdentity(plugin.distribution)));
      client.setQueriesData<components["schemas"]["PluginSearch"]>(
        { queryKey: keys.system.plugin.search.all },
        (current) =>
          current
            ? {
                ...current,
                plugins: current.plugins.map((plugin) => ({
                  ...plugin,
                  installed: installed.has(pluginIdentity(plugin.name)),
                })),
              }
            : current,
      );
      void client.invalidateQueries({ queryKey: keys.system.plugin.all });
      void client.invalidateQueries({ queryKey: keys.ui.all });
    },
    onError: (_error, variables) => {
      // A lost response is uncertain; reconcile reads without replaying an installation.
      void client.invalidateQueries({ queryKey: keys.system.plugin.all });
      if ("add" in variables && variables.operationId)
        void client.invalidateQueries({ queryKey: keys.system.plugin.operation(variables.operationId) });
    },
  });
};

/** PEP 503 distribution identity; presentation casing and separators do not identify a different installation. */
export const pluginIdentity = (name: string) => name.toLowerCase().replace(/[-_.]+/g, "-");

/** Wait until `hz ui` answers again after a restart: `/system/info` with the same token, every `interval` ms. */
export async function waitForServer(interval = 500, attempts = 120): Promise<boolean> {
  for (let attempt = 0; attempt < attempts; attempt += 1) {
    await new Promise((resolve) => setTimeout(resolve, interval));
    try {
      const { response } = await api.GET("/system/info");
      if (response.ok) return true;
    } catch {
      // Not listening yet: the restarting process hasn't taken over the socket's backlog.
    }
  }
  return false;
}

/** `POST /api/restart`: `hz ui` runs itself again with the same port and token; then the page reloads. */
export const useRestartServer = ({
  reload = () => window.location.reload(),
  interval = 500,
}: {
  reload?: () => void;
  interval?: number;
} = {}) =>
  useMutation({
    mutationFn: async () => {
      // Over the app from the moment it is asked, until the reload brings it back.
      splash.send({ type: "restart", at: performance.now() });
      try {
        await unwrap(api.POST("/restart"));
      } catch (error) {
        // The connection dropped as the process replaced itself: it is restarting all the same.
        if (!unreachableError(error)) {
          splash.send({ type: "restart-refused" });
          throw error;
        }
      }
      if (!(await waitForServer(interval))) {
        splash.send({ type: "restart-failed" });
        throw new Error("hz ui didn't answer again; start it in a terminal: hz ui serve");
      }
      reload();
    },
  });
