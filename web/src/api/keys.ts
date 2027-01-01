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
    onThisMacAll: ["ai", "on-this-mac"],
    onThisMac: (on: boolean) => ["ai", "on-this-mac", on] as const,
    access: {
      all: ["ai", "access"],
      key: ["ai", "access", "key"],
      list: ["ai", "access", "list"],
      /** What the Mac app says of a key on the person's Macs: under `all`, so it is asked again after a key changed. */
      shared: (option: string) => ["ai", "access", "shared", option] as const,
    },
    models: ["ai", "models"],
    usage: (period: string) => ["ai", "usage", period] as const,
  },
  heinzel: {
    /** Everything about every Heinzel: for a press after which none of it may be as it was. */
    all: ["heinzel"],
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
    chatModel: (session: string) => ["heinzel", "chat-model", session] as const,
    /** What the jobs of a Heinzel run on; `choice`: what somebody looks at before it is saved. */
    jobModel: (session: string, job: string, choice: string) => ["heinzel", "job-model", session, job, choice] as const,
    jobModels: (session: string) => ["heinzel", "job-model", session] as const,
    chatTurnSteps: (session: string, turn: Part, step?: Part) =>
      ["heinzel", "chat-turn-steps", session, turn, step] as const,
    changes: (session: string) => ["heinzel", "changes", session] as const,
    /** What all of them do by themselves in so many days. */
    coming: (days: number) => ["heinzel", "coming", days] as const,
    home: (session: string) => ["heinzel", "home", session] as const,
    life: (session: string) => ["heinzel", "life", session] as const,
    mind: (session: string) => ["heinzel", "mind", session] as const,
    /** What the person wants of every Heinzel: `text`, what Heinzels `noted`, files of other programs that are `there`. */
    person: (what: "text" | "noted" | "there") => ["heinzel", "person", what] as const,
    skills: {
      all: ["heinzel", "skills"],
      lists: ["heinzel", "skills", "list"],
      list: (away: boolean) => ["heinzel", "skills", "list", away] as const,
      of: (session: string, newest: Part) => ["heinzel", "skills", "list", session, newest] as const,
      one: (name: string, number: number | null) => ["heinzel", "skills", "one", name, number] as const,
    },
    /** What Heinzels made: widgets on Today and in the top bar. */
    artifacts: ["heinzel", "artifacts"],
    /** Only what one of them made; without one it is the key above. */
    artifactsOf: (session?: string) => ["heinzel", "artifacts", ...(session ? ["of", session] : [])],
    artifactValue: (maker: string, artifact: string, version: string) =>
      ["heinzel", "artifacts", maker, artifact, version] as const,
    devicePreview: (maker: string, artifact: string, version: string) =>
      ["heinzel", "artifacts", maker, artifact, version, "devices"] as const,
    /** What it did in its person's calendar and files. */
    hands: (session: string) => ["heinzel", "hands", session] as const,
    calendarSuggestions: ["heinzel", "calendar-suggestions"],
    nights: (session: string) => ["heinzel", "nights", session] as const,
    outsideAgents: ["heinzel", "outside-agents"],
    /** The scheduled tasks of Claude that a Heinzel takes over. */
    takeover: {
      all: ["heinzel", "takeover"],
      list: ["heinzel", "takeover", "list"],
      plan: (task: string) => ["heinzel", "takeover", "plan", task] as const,
      compared: (task: string) => ["heinzel", "takeover", "compared", task] as const,
    },
    ownSchedule: (session: string) => ["heinzel", "own-schedule", session] as const,
    /** The triggers of its tasks as they stand now (ADR 0264). */
    taskRules: {
      all: (session: string) => ["heinzel", "task-rule", session] as const,
      one: (session: string, task: string) => ["heinzel", "task-rule", session, task] as const,
    },
    /** What is on the alert screen now, and what each Heinzel may bring up on it. */
    alerts: ["heinzel", "alerts"],
    alertRights: (session: string) => ["heinzel", "alert-rights", session] as const,
    /** What it goes by, and with a file its text now and before. */
    goesBy: (session: string, ...what: readonly Part[]) => ["heinzel", "goes-by", session, ...what] as const,
    folders: (path: Part) => ["heinzel", "folders", path] as const,
    toolPlaces: {
      all: ["heinzel", "tool-places"],
      of: (session?: string) => ["heinzel", "tool-places", session ?? null] as const,
    },
    /** What was given to it in this chat. */
    heard: (session: string, newest: Part) => ["heinzel", "heard", session, newest] as const,
    things: {
      all: (session: string) => ["heinzel", "things", session] as const,
      of: (session: string, newest: Part) => ["heinzel", "things", session, newest] as const,
    },
    pointList: (session: string, words: string) => ["heinzel", "point-list", session, words] as const,
    thingView: (session: string, thing: string, page: number, size: "large" | "small") =>
      ["heinzel", "thing-view", session, thing, page, size] as const,
    webPicture: (session: string, file: string) => ["heinzel", "web-picture", session, file] as const,
    chatTurnState: (session: string, request: Part) => ["heinzel", "chat-turn-state", session, request] as const,
    /** The same state, read by the window that waits for the answer: what was said and done so far. */
    chatTurnSoFar: (session: string, request: string, authority: number) =>
      ["heinzel", "chat-turn-state", session, request, authority, "so far"] as const,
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
    /** What runs beside this chat's answers; `newest` is the newest message, so each answer brings it anew. */
    /** What a Heinzel has done, as its lists and as one opened entry of them. */
    done: {
      all: (session: string) => ["heinzel", "done", session] as const,
      files: (session: string, words: string) => ["heinzel", "done", session, "files", words] as const,
      changes: (session: string, one: string) => ["heinzel", "done", session, "changes", one] as const,
      file: (session: string, one: string) => ["heinzel", "done", session, "file", one] as const,
      works: (session: string, words: string) => ["heinzel", "done", session, "works", words] as const,
      work: (session: string, one: string) => ["heinzel", "done", session, "work", one] as const,
      calls: (session: string, words: string, tool: string, failed: boolean) =>
        ["heinzel", "done", session, "calls", words, tool, failed] as const,
      /** `how` it stands: read anew once it has ended, or when all of it is asked for. */
      call: (session: string, one: number, ...how: string[]) =>
        ["heinzel", "done", session, "call", one, ...how] as const,
      /** Every call of one answer. */
      turn: (session: string, turn: string) => ["heinzel", "done", session, "turn", turn] as const,
    },
    commands: (session: string, newest: Part) => ["heinzel", "commands", session, newest] as const,
    /** Whether any Heinzel may run commands here, and what runs. */
    commandsOfAll: ["heinzel", "commands"],
    /** What it wrote to others and got from them in the last `days`. */
    allCrewMessages: ["heinzel", "messages"] as const,
    crewMessages: (session: string, days: number, newest: Part) =>
      ["heinzel", "messages", session, days, newest] as const,
    /** A chat by its days and sections, as of its newest message. */
    chatTimes: (session: string, zone: string, newest: Part) =>
      ["heinzel", "chat-times", session, zone, newest] as const,
    /** What was found in one chat, or in all of them (null). */
    chatFind: (session: string | null, zone: string, newest: Part, asked: object) =>
      ["heinzel", "chat-find", session, zone, newest, asked] as const,
    chatTimesOf: (session: string) => ["heinzel", "chat-times", session] as const,
    dataRights: {
      all: (session: string) => ["heinzel", "data-rights", session] as const,
      at: (session: string, newest: Part) => ["heinzel", "data-rights", session, newest] as const,
    },
    webSearches: {
      all: (session: string) => ["heinzel", "web-searches", session] as const,
      at: (session: string, newest: Part) => ["heinzel", "web-searches", session, newest] as const,
    },
    notes: {
      all: ["heinzel", "notes"],
      list: (words: string, tag: string, away: boolean, limit: number) =>
        ["heinzel", "notes", "list", words, tag, away, limit] as const,
      one: (note: string) => ["heinzel", "notes", "one", note] as const,
      graph: ["heinzel", "notes", "graph"],
    },
    /** Who changed which file of the shared folder. */
    noteFiles: ["heinzel", "note-files"],
    /** A file that a note links: one page of it as it was at `changed`, and what can go into a note. */
    noteFile: {
      view: (path: string, changed: string, page: number, size: "small" | "large") =>
        ["heinzel", "note-file", path, changed, page, size] as const,
      toLink: (words: string, note: string) => ["heinzel", "files-to-link", words, note] as const,
    },
    /** Who talks with whom, and what two of them said. */
    crewNet: (days: number | null, session: string | null, newest: string) =>
      ["heinzel", "crew-net", days, session, newest] as const,
    crewTalk: (line: string, days: number | null, limit: number) =>
      ["heinzel", "crew-talk", line, days, limit] as const,
    topics: {
      all: ["heinzel", "topics"],
      one: (topic: string, words: string, limit: number) => ["heinzel", "topics", "one", topic, words, limit] as const,
      /** What one Heinzel follows and where it writes. */
      ofAll: ["heinzel", "topics", "of"],
      of: (session: string) => ["heinzel", "topics", "of", session] as const,
    },
    /** What it has to do. */
    todo: (session: string) => ["heinzel", "todo", session] as const,
    webSearchStanding: ["heinzel", "web-search-standing"],
    discover: ["heinzel", "discover"],
    /** What the chat's side panel reads; `newest` is the newest message, so each answer brings it anew. */
    inside: {
      all: (session: string) => ["heinzel", "inside", session] as const,
      of: (session: string, newest: Part) => ["heinzel", "inside", session, newest] as const,
    },
    /** How full its room is with this chat, and with what. */
    roomAll: ["heinzel", "room"],
    room: {
      all: (session: string) => ["heinzel", "room", session] as const,
      of: (session: string, newest: Part) => ["heinzel", "room", session, newest] as const,
      summary: (session: string, at: string | null) => ["heinzel", "room", session, "summary", at] as const,
      /** Every single thing in it, and not only the largest. */
      every: (session: string, newest: Part) => ["heinzel", "room", session, "every", newest] as const,
      /** What one answer did that stays. */
      done: (session: string, turn: string) => ["heinzel", "room", session, "done", turn] as const,
      /** What it had for one answer; that never changes. */
      had: (session: string, turn: string) => ["heinzel", "room", session, "had", turn] as const,
      /** One thing of it, word for word: `of` an answer's turn, or of the newest message. */
      text: (session: string, of: string, ref: string) => ["heinzel", "room", session, "text", of, ref] as const,
    },
    chatToolsAll: ["heinzel", "chat-tools"],
    chatTools: (session: string, place: Part) => ["heinzel", "chat-tools", session, place] as const,
    /** The folders its person gave it. */
    givenFolders: (session: string) => ["heinzel", "given-folders", session] as const,
    graph: ["heinzel", "graph"],
    deletionPreview: (session: string) => ["heinzel", "deletion-preview", session] as const,
    inputSnapshotHistory: (session: string) => ["heinzel", "input-snapshot-history", session] as const,
    jobPlaces: ["heinzel", "job-places"],
    jobs: (session: string) => ["heinzel", "jobs", session] as const,
    /** The jobs of every Heinzel, with what came of the cards in each chat. */
    jobsOfAll: ["heinzel", "jobs"],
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
    neighbours: ["heinzel", "neighbours"],
    workflow: (connection: string | null, session: string) => ["heinzel", "workflow", connection, session] as const,
    /** Every message that waits for another workspace. */
    allKept: ["heinzel", "kept"],
    kept: (connection: string, heinzel: string) => ["heinzel", "kept", connection, heinzel] as const,
    move: (session: string) => ["heinzel", "move", session] as const,
    workspaces: ["heinzel", "workspaces"],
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
    /** `hz system place show`: where this device is, and where the workspace. */
    place: ["system", "place"],
    /** `hz system place named`: the places the person named. */
    namedPlaces: ["system", "named-places"],
    /** `hz system channel`: the channel's statement and what Dev takes today, for the channel it was asked for. */
    channel: (value: unknown) => ["system", "channel", value] as const,
    changelog: (newer: boolean) => ["system", "changelog", newer] as const,
    config: { show: ["system", "config", "show"] },
    connector: {
      /** The press that starts a sign-in; the cards and rows of one connector share it, those of one account theirs. */
      connect: (name: string, epoch: number, account = "") =>
        ["system", "connector", "connect", name, epoch, account] as const,
      access: (name: string | null, epoch: number, live = false, account = "") =>
        ["system", "connector", "access", name, epoch, live, account] as const,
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
        /** A Heinzel's chats with cards and what each card became. */
        ofHeinzel: (session: string) => ["system", "runner", "chat", "heinzel-actions", session] as const,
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
