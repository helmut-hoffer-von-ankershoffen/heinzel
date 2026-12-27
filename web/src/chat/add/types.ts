// What goes along with a message: a photo, a file or a folder (ADR 0214).
import type { SchemaAdded, SchemaAdding } from "@/api/client";

/** One thing as hz keeps it. `preview` is a small JPEG in base64, empty for what has no picture and in a kept draft. */
export type Thing = SchemaAdded;
export type ThingKind = Thing["kind"];
/** What this chat takes, asked for as something is added for the first time. */
export type Adding = SchemaAdding;

/** One tile above the words: still on its way, here, or refused with the reason. */
export type Tile = {
  key: string;
  name: string;
  bytes: number;
  kind: ThingKind;
  /** A `data:` address of its small picture; empty until there is one. */
  shown: string;
  state: "going" | "here" | "refused";
  /** How much of it hz has, 0 to 1. */
  part: number;
  why?: string;
  thing?: Thing;
};
