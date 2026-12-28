// Messages of outside agents that give Heinzels tasks (ADR 0247); assembled in ../i18n.ts (ADR 0039).
export const outside = {
  "outside.ask": "May {agent} hear what {name} read in {kinds}?",
  "outside.goes": "It says it belongs to {company}, so what it hears goes there.",
  "outside.goes.unknown": "hz doesn't know which AI company is behind it.",
  "outside.claim": "Any program on this computer can use this name.",
  "outside.more.one": "One more answer for it waits and goes out as well.",
  "outside.more.many": "{count} more answers for it wait and go out as well.",
  "outside.task": "It asked for",
  "outside.answer": "The answer that waits",
  "outside.holds":
    "After a yes, later answers go out without asking, from all your Heinzels, until you take it away in Settings, MCP.",
  "outside.yes": "Yes, it may",
  "outside.no": "No",
  "outside.wanted": "“{agent}”, a program outside, asked for this.",
  "outside.done": "Done. The agent gets the answer when it looks next.",
  "outside.title": "Agents that work with your Heinzels",
  "outside.about":
    "They find a Heinzel, give it a task and ask how far it is. What it would change or send still waits for your own press.",
  "outside.here": "Programs on this Mac",
  "outside.overHttp": "Also agents with a token, from the next start of hz",
  "outside.connect": "To connect Claude Code, copy this command and run it once:",
  "outside.connectFar":
    "On another Mac of yours run this one. In place of MAC goes the name by which ssh reaches this Mac without a password:",
  "outside.none": "None yet.",
  "outside.unavailable": "Couldn't load the agents. Reload to try.",
  "outside.unknown": "AI company not known",
  "outside.lastUsed": "Last used {when}",
  "outside.neverUsed": "Not used yet",
  "outside.tasks": "Tasks: {count}",
  "outside.hears": "May hear about: {kinds}",
  "outside.away": "You took its access away.",
  "outside.takeAwayHelp":
    "A program on this computer gives its own name. “Take away” holds for that name only: the same program can come back with another one, and then you are asked anew.",
  "outside.takeAway": "Take away",
  "outside.takeAwayOf": "Take away: {agent}",
  "outside.letIn": "Let in again",
  "outside.letInOf": "Let in again: {agent}",
} as const;
