// The only place a query or mutation key is written (see the web construction ADR); everything else reads `keys`.
export const keys = {
  _web: { mcp: ["_web", "mcp"] },
  ai: {
    access: {
      all: ["ai", "access"],
      key: ["ai", "access", "key"],
      list: ["ai", "access", "list"],
    },
    models: ["ai", "models"],
  },
  heinzel: {
    discover: ["heinzel", "discover"],
    graph: ["heinzel", "graph"],
    level: (sessionId: string) => ["heinzel", "level", sessionId] as const,
    list: ["heinzel", "list"],
    playbooks: ["heinzel", "playbooks"],
    sessions: ["heinzel", "sessions"],
    show: (name: string) => ["heinzel", "show", name] as const,
  },
  org: {
    show: ["org", "show"],
  },
  system: {
    capability: { list: ["system", "capability", "list"] },
    changelog: (newer: boolean) => ["system", "changelog", newer] as const,
    config: { show: ["system", "config", "show"] },
    connector: {
      flow: (flow: string | null, epoch: number) => ["system", "connector", "flow", flow, epoch] as const,
      list: ["system", "connector", "list"],
    },
    daemon: {
      jobs: ["system", "daemon", "jobs"],
      status: ["system", "daemon", "status"],
    },
    doctor: ["system", "doctor"],
    expert: ["system", "expert"],
    info: ["system", "info"],
    notify: { list: ["system", "notify", "list"] },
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
    released: (version: string) => ["system", "changelog", "released", version] as const,
    runner: {
      chat: {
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
  ui: {
    all: ["ui"],
    navigation: ["ui", "navigation"],
    status: ["ui", "status"],
  },
  "workspace-version": ["workspace-version"],
} as const;
