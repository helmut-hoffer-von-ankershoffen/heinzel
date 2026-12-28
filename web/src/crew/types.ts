// What hz answers about what the Heinzels do together (ADR 0217, 0224), by the short names these files use.
import type { components } from "@/api/schema";

type Schemas = components["schemas"];

/** One Heinzel, wherever it lives. `workspace` empty: here. */
export type Address = Schemas["Address"];
export type Reached = Schemas["Reached"];
export type CrewMessage = Schemas["HeinzelMessage"];
export type CrewMessages = Schemas["HeinzelMessages"];
/** A command, or a helper: an assistant the Heinzel sent for one task. */
export type CommandView = Schemas["CommandView"];
export type Commands = Schemas["CommandList"];
