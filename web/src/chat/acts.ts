// What a press on an action card does, in hz's own words: "Send the mail" and not "Do it". A connected server names its
// tools itself, so its name counts only where the whole of it is a plain one, such as `create_event`, and the fields fit;
// for every other the press stays "Do it", and the card's title says which tool of which server it is.
import type { SchemaChatAction } from "@/api/client";
import { type MessageKey, t } from "@/i18n";

type Asked = Pick<SchemaChatAction, "module" | "operation" | "arguments">;
/** How the modules of connected servers begin; every other one says itself what it does. */
const CONNECTED = "mcp:";

/** `does`: the act in plain words, for a connected server's tool. `undo`: what a person says to have it taken back;
 * nothing calls a mail back, and `final` says so. */
export type Act = { yes: MessageKey; does?: MessageKey; undo?: MessageKey; final?: MessageKey };

const OWN: Record<string, Act> = {
  "tracker.file": { yes: "chat.act.file" },
  "tracker.note": { yes: "chat.act.note" },
  "system.config.set": { yes: "chat.act.setting", undo: "chat.act.setting.undo" },
};
const SEND_MAIL: Act = { yes: "chat.act.mail", does: "chat.act.mail.does", final: "chat.act.mail.final" };
const ANSWER_MAIL: Act = { yes: "chat.act.reply", does: "chat.act.reply.does", final: "chat.act.mail.final" };
const DRAFT: Act = { yes: "chat.act.draft", does: "chat.act.draft.does" };
const SEND_MESSAGE: Act = { yes: "chat.act.message", does: "chat.act.message.does" };
const ADD_EVENT: Act = { yes: "chat.act.event", does: "chat.act.event.does", undo: "chat.act.event.undo" };
const CHANGE_EVENT: Act = {
  yes: "chat.act.eventChange",
  does: "chat.act.eventChange.does",
  undo: "chat.act.eventChange.undo",
};
const REMOVE_EVENT: Act = {
  yes: "chat.act.eventRemove",
  does: "chat.act.eventRemove.does",
  undo: "chat.act.eventRemove.undo",
};

/** Words in a tool's name that say whose it is, not what it does. */
const WHOSE = new Set(["google", "gmail", "gcal", "outlook", "slack", "teams", "calendar", "a", "an", "the", "new"]);

/** `gmail_sendEmail` as "send email". */
const said = (operation: string) =>
  operation
    .replace(/([a-z\d])([A-Z])/g, "$1 $2")
    .toLowerCase()
    .split(/[^a-z\d]+/)
    .filter((word) => word && !WHOSE.has(word))
    .join(" ");

const names = (given: Asked["arguments"]) => Object.keys(given ?? {});
const isMail = ({ module, operation, arguments: given }: Asked) =>
  /mail/i.test(`${module} ${operation}`) || names(given).some((name) => /^subject$/i.test(name));
const isCalendar = ({ module, operation, arguments: given }: Asked) =>
  /calendar|gcal/i.test(`${module} ${operation}`) || names(given).some((name) => /^start/i.test(name));

export function actOf(action: Asked): Act | null {
  const own = OWN[`${action.module}.${action.operation}`];
  if (own) return own;
  const does = said(action.operation);
  const [, verb] = /^(\w+) (?:event|meeting|appointment)$/.exec(does) ?? [];
  if (verb) {
    if (!isCalendar(action)) return null;
    if (/^(create|add|insert)$/.test(verb)) return ADD_EVENT;
    if (/^(update|change|move|edit)$/.test(verb)) return CHANGE_EVENT;
    return /^(delete|remove|cancel)$/.test(verb) ? REMOVE_EVENT : null;
  }
  if (isMail(action)) {
    if (/^send( e?mail| message)?$/.test(does)) return SEND_MAIL;
    if (/^((create|save) )?(e?mail )?draft( e?mail| message)?$/.test(does)) return DRAFT;
    if (/^(send )?reply( e?mail| message)?$/.test(does)) return ANSWER_MAIL;
    return null;
  }
  return /^(send|post) message$/.test(does) ? SEND_MESSAGE : null;
}

/** What an action would do, as people say it. For a connected server's tool that is hz's word for the act: then
 * `through` is the server, which a person has to know, and the tool's own name stands in the details. */
export function wishOf(action: Asked & Pick<SchemaChatAction, "does" | "tool">) {
  const act = action.module.startsWith(CONNECTED) ? actOf(action) : null;
  if (!act?.does) return { does: action.does, through: "", final: "" };
  const [named, end] = [action.tool.replace(/^mcp__/, ""), `__${action.operation}`];
  const server = named.endsWith(end) ? named.slice(0, -end.length) : "";
  return {
    does: t(act.does),
    through: server || action.module.slice(CONNECTED.length),
    final: act.final ? t(act.final) : "",
  };
}

const RECIPIENT = /^(to|cc|bcc|(to[ _]?)?recipients?)$/i;
/** A field of a card for somebody who gets it. */
export const isRecipient = (name: string) => RECIPIENT.test(name);
const NAMES_SOMEBODY = new RegExp(`${RECIPIENT.source}|thread|reply`, "i");

function filled(value: unknown): boolean {
  if (Array.isArray(value)) return value.some(filled);
  return typeof value === "string" ? value.trim() !== "" : value !== null && value !== undefined;
}

/** Whether an action would send a mail that nobody gets, so that it can't be carried out. The tools that send mail come
 * from connected servers, whose fields go by many names: where a name says nothing, nothing is held back. A draft may
 * lack the address, and an answer goes to whoever is in the thread. */
export function lacksRecipient(action: Asked): boolean {
  if (!isMail(action) || /draft/i.test(action.operation)) return false;
  const whom = Object.entries(action.arguments ?? {}).filter(([name]) => NAMES_SOMEBODY.test(name));
  return whom.length > 0 && !whom.some(([, value]) => filled(value));
}

/** Whether the card's values say all that would be sent. A field left empty, an id hz passes along, or a character
 * nobody sees is not among them as it is: then the exact arguments are worth a look. */
export function saysAll({ values, arguments: given }: Pick<SchemaChatAction, "values" | "arguments">): boolean {
  const shown = new Set((values ?? []).filter((each) => !each.own).map((each) => each.value));
  const plain = (value: unknown): string | null => {
    if (typeof value === "boolean") return value ? "Yes" : "No";
    if (typeof value === "string" || typeof value === "number") return String(value);
    if (!Array.isArray(value)) return null;
    const lines = value.map(plain);
    return lines.includes(null) ? null : lines.join("\n");
  };
  return Object.values(given ?? {}).every((value) => {
    const text = filled(value) ? plain(value) : null;
    return text !== null && shown.has(text);
  });
}
