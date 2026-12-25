// The only place a query or mutation key is written (see the web construction ADR); everything else reads `keys`.
/** A value a key is told apart by: an id, a cursor, a count, or nothing yet. */
type Part = string | number | null | undefined;

export const keys = {
  /** What only the desktop or phone app knows; never the server's API. */
  app: {
    machines: ["app", "machines"],
    machine: (id: string, kind: string) => ["app", "machine", id, kind] as const,
  },
  _web: { mcp: ["_web", "mcp"], mcpHarness: ["_web", "mcp", "harness"], mcpOwned: ["_web", "mcp", "owned"] },
  ai: {
    access: {
      all: ["ai", "access"],
      key: ["ai", "access", "key"],
      list: ["ai", "access", "list"],
    },
    models: ["ai", "models"],
    usage: (period: string) => ["ai", "usage", period] as const,
  },
  heinzel: {
    agentContractReview: (session: string, request: Part) =>
      ["heinzel", "agent-contract-review", session, request] as const,
    agentProposal: (session: string) => ["heinzel", "agent-proposal", session] as const,
    agentSchedule: (session: string, request: Part) => ["heinzel", "agent-schedule", session, request] as const,
    agentScheduleContractReview: {
      all: (session: string) => ["heinzel", "agent-schedule-contract-review", session] as const,
      show: (session: string, request: Part) =>
        ["heinzel", "agent-schedule-contract-review", session, request] as const,
    },
    agentSchedules: {
      all: (session: string) => ["heinzel", "agent-schedules", session] as const,
      page: (session: string, cursor: Part) => ["heinzel", "agent-schedules", session, cursor] as const,
    },
    capturedWriteActivity: {
      all: ["heinzel", "captured-write-activity"],
      show: (view: string, session: string, before: Part) =>
        ["heinzel", "captured-write-activity", view, session, before] as const,
    },
    chatTurnSteps: (session: string, turn: Part, step?: Part) =>
      ["heinzel", "chat-turn-steps", session, turn, step] as const,
    changes: (session: string) => ["heinzel", "changes", session] as const,
    chatTurnState: (session: string, request: Part) => ["heinzel", "chat-turn-state", session, request] as const,
    connectedReadOptions: (session: string) => ["heinzel", "connected-read-options", session] as const,
    connectedReadReview: (session: string, request: Part) =>
      ["heinzel", "connected-read-review", session, request] as const,
    connectedReadSet: {
      all: (session: string) => ["heinzel", "connected-read-set", session] as const,
      approval: (session: string, owner: string) =>
        ["heinzel", "connected-read-set", session, owner, "approval"] as const,
      chat: (session: string, owner: string, chat: Part) =>
        ["heinzel", "connected-read-set", session, owner, "chat", chat] as const,
      options: (session: string, owner: string) =>
        ["heinzel", "connected-read-set", session, owner, "options"] as const,
      owner: (session: string, owner: string) => ["heinzel", "connected-read-set", session, owner] as const,
      proposal: (session: string, owner: string) =>
        ["heinzel", "connected-read-set", session, owner, "proposal"] as const,
      review: (session: string, owner: string, request: Part) =>
        ["heinzel", "connected-read-set", session, owner, "review", request] as const,
      suggestion: (session: string, owner: string) =>
        ["heinzel", "connected-read-set", session, owner, "suggestion"] as const,
    },
    connectedReadSetContext: (session: string) => ["heinzel", "connected-read-set-context", session] as const,
    connectedReadState: (session: string) => ["heinzel", "connected-read-state", session] as const,
    dataRights: {
      all: (session: string) => ["heinzel", "data-rights", session] as const,
      at: (session: string, newest: Part) => ["heinzel", "data-rights", session, newest] as const,
    },
    discover: ["heinzel", "discover"],
    graph: ["heinzel", "graph"],
    inputSnapshotHistory: (session: string) => ["heinzel", "input-snapshot-history", session] as const,
    jobs: (session: string) => ["heinzel", "jobs", session] as const,
    jobRuns: {
      all: (session: string) => ["heinzel", "job-runs", session] as const,
      job: (session: string, job: string) => ["heinzel", "job-runs", session, job] as const,
      run: (session: string, run: string) => ["heinzel", "job-runs", session, "run", run] as const,
    },
    level: (sessionId: string) => ["heinzel", "level", sessionId] as const,
    levels: ["heinzel", "level"],
    latestScheduleSuggestion: (session: string) => ["heinzel", "latest-schedule-suggestion", session] as const,
    latestSourceSuggestion: (session: string) => ["heinzel", "latest-source-suggestion", session] as const,
    list: ["heinzel", "list"],
    notificationProposal: (session: string, request: Part) =>
      ["heinzel", "notification-proposal", session, request] as const,
    notificationProposals: {
      all: (session: string) => ["heinzel", "notification-proposals", session] as const,
      page: (session: string, cursor: Part) => ["heinzel", "notification-proposals", session, cursor] as const,
    },
    playbooks: ["heinzel", "playbooks"],
    profileProposal: (session: string) => ["heinzel", "profile-proposal", session] as const,
    records: {
      all: (session: string) => ["heinzel", "records", session] as const,
      at: (session: string, authority: Part) => ["heinzel", "records", session, authority] as const,
    },
    releaseDraftActivity: {
      all: ["heinzel", "release-draft-activity"],
      show: (authority: Part, session: string) => ["heinzel", "release-draft-activity", authority, session] as const,
    },
    scheduledNotificationAttempts: {
      all: (session: string) => ["heinzel", "scheduled-notification-attempts", session] as const,
      needsReview: (session: string) =>
        ["heinzel", "scheduled-notification-attempts", session, "needs-review"] as const,
      page: (session: string, cursor: Part) => ["heinzel", "scheduled-notification-attempts", session, cursor] as const,
    },
    /** One durable session; a history page adds its cursor (`session(id)` alone also covers every page). */
    session: (session: string, ...page: string[]) => ["heinzel", "session", session, ...page] as const,
    sessions: ["heinzel", "sessions"],
    show: (name: string) => ["heinzel", "show", name] as const,
    toolActivity: {
      all: (session: string) => ["heinzel", "tool-activity", session] as const,
      limit: (session: string, limit: number) => ["heinzel", "tool-activity", session, limit] as const,
    },
  },
  org: {
    all: ["org"],
    show: ["org", "show"],
    meetings: ["org", "meetings"],
    reminders: ["org", "calendar-reminders-status"],
    /** The meetings of every week that was read, for a round over all of them. */
    everyWeek: ["org", "calendar"],
    calendar: (offset: number) => ["org", "calendar", offset] as const,
    agenda: ["org", "agenda"],
    calendars: ["org", "calendars"],
  },
  suggest: { ready: ["suggest", "ready"], list: ["suggest", "list"] },
  system: {
    bookmark: { list: ["system", "bookmark", "list"] },
    capability: { list: ["system", "capability", "list"] },
    /** `hz system channel`: the channel's statement and what Dev takes today, for the channel it was asked for. */
    channel: (value: unknown) => ["system", "channel", value] as const,
    changelog: (newer: boolean) => ["system", "changelog", newer] as const,
    config: { show: ["system", "config", "show"] },
    connector: {
      access: (name: string | null, epoch: number, live = false) =>
        ["system", "connector", "access", name, epoch, live] as const,
      /** Every connector's access, to refetch after a sign-in changed what it holds. */
      accesses: ["system", "connector", "access"],
      flow: (flow: string | null, epoch: number) => ["system", "connector", "flow", flow, epoch] as const,
      list: ["system", "connector", "list"],
    },
    daemon: {
      jobs: ["system", "daemon", "jobs"],
      status: ["system", "daemon", "status"],
    },
    doctor: ["system", "doctor"],
    doctorActivity: (window: number) => ["system", "doctor", "activity", window] as const,
    expert: ["system", "expert"],
    info: ["system", "info"],
    notify: {
      list: ["system", "notify", "list"],
      push: ["system", "notify", "push"],
      thisDevice: ["system", "notify", "push", "this-device"],
    },
    plugin: {
      all: ["system", "plugin"],
      change: ["system", "plugin", "change"],
      list: ["system", "plugin", "list"],
      operation: (id: string | null) => ["system", "plugin", "operation", id] as const,
      pending: ["system", "plugin", "pending"],
      search: {
        all: ["system", "plugin", "search"],
        text: (text: string) => ["system", "plugin", "search", text] as const,
      },
      showcase: (spec: string) => ["system", "plugin", "showcase", spec] as const,
    },
    news: (newer: boolean) => ["system", "changelog", "news", newer] as const,
    released: (version: string) => ["system", "changelog", "released", version] as const,
    runner: {
      chat: {
        /** A runner chat seen from one durable session: the chat's own key, scoped by authority and session. */
        durable: (id: string, authority: Part, session: string) =>
          ["system", "runner", "chat", "show", id, "durable", authority, session] as const,
        show: (id: string) => ["system", "runner", "chat", "show", id] as const,
      },
    },
    theme: {
      list: ["system", "theme", "list"],
      signals: ["system", "theme", "signals"],
    },
    write: { list: ["system", "write", "list"] },
  },
  team: {
    show: ["team", "show"],
  },
  menubar: {
    needs: ["menubar", "needs"],
  },
  ui: {
    all: ["ui"],
    browserCookies: {
      imported: ["ui", "browser", "cookie", "imported"],
      preview: (profile: string) => ["ui", "browser", "cookie", "preview", profile] as const,
      previews: ["ui", "browser", "cookie", "preview"],
      profiles: ["ui", "browser", "cookie", "profiles"],
      status: ["ui", "browser", "cookie", "status"],
    },
    navigation: ["ui", "navigation"],
    savesOnClick: ["ui", "saves-on-click"],
    status: ["ui", "status"],
    waiting: ["ui", "waiting"],
    widget: (id: string) => ["ui", "widgets", id] as const,
    widgets: ["ui", "widgets"],
  },
  "view-data": {
    all: ["view-data"],
    of: (id: string) => ["view-data", id] as const,
  },
  web: {
    autoUpdate: ["web", "auto-update"],
    autoUpdateLog: ["web", "auto-update", "log"],
    pluginRefresh: (name: string) => ["web", "plugin-refresh", name] as const,
  },
  "workspace-version": ["workspace-version"],
} as const;
