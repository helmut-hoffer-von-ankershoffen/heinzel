import { expect, it } from "vitest";
import { t } from "@/i18n";
import { actOf, lacksRecipient, saysAll, wishOf } from "./acts";

const press = (operation: string, given: object = {}, module = "mcp:1") => {
  const act = actOf({ module, operation, arguments: given as Record<string, never> });
  return act && t(act.yes);
};
const letter = { to: "a@b.example", subject: "The trip" };
const date = { title: "Dentist", start: "2026-03-04T15:15" };

it.each([
  ["send_email", letter, "Send the mail"],
  ["gmail_sendEmail", letter, "Send the mail"],
  ["send_message", letter, "Send the mail"],
  ["send_message", { channel: "home", text: "Hi" }, "Send the message"],
  ["create_draft", letter, "Save the draft"],
  ["reply_email", { text: "Yes" }, "Send the answer"],
  ["create_event", date, "Put it in the calendar"],
  ["google_calendar_create_event", {}, "Put it in the calendar"],
  ["update-event", date, "Change it in the calendar"],
  ["delete_calendar_event", { id: "1" }, "Take it out of the calendar"],
])("names the act of %s", (operation, given, words) => {
  expect(press(operation, given)).toBe(words);
});

it.each([
  ["create_event", { name: "signup", distinct_id: "7" }], // an event of a statistics server
  ["create_calendar", date],
  ["send_email_and_delete_event", { ...letter, ...date }],
  ["delete_mail", letter],
  ["send_draft", letter],
  ["manage_event", date],
])("has no word of its own for %s", (operation, given) => {
  expect(press(operation, given)).toBeNull();
});

it("knows an event also on a server that has mail, too", () => {
  expect(press("create_event", date, "mcp:mail-and-calendar")).toBe("Put it in the calendar");
});

it("names what hz does itself", () => {
  expect(press("file", { title: "Export stops" }, "tracker")).toBe("File the work item");
  expect(press("set", { key: "ui.theme" }, "system.config")).toBe("Change the setting");
  expect(press("set", { key: "ui.theme" })).toBeNull(); // a connected server's own `set`
});

it("says a connected server's plain tool as people do, and through which server; everything else as hz says it", () => {
  const does = "use “send_email” of the connected server “post”";
  const wish = (module: string, operation = "send_email") =>
    wishOf({ module, operation, arguments: letter, does, tool: `mcp__post__${operation}` });
  expect(wish("mcp:1")).toEqual({ does: "send a mail", through: "post", final: "It can’t be taken back." });
  expect(wish("mcp:1", "send(email"), "a name that is no plain text").toMatchObject({ through: "post" });
  expect(wish("mcp:1", "mail_merge")).toEqual({ does, through: "", final: "" });
  expect(wish("letters")).toEqual({ does, through: "", final: "" });
});

const mail = (given: object, operation = "send_email") =>
  lacksRecipient({ module: "mcp:1", operation, arguments: { subject: "The trip", body: "He can come.", ...given } });

it("knows a mail that nobody would get", () => {
  for (const to of ["", "  ", [], [""], null]) expect(mail({ to }), JSON.stringify(to)).toBe(true);
  expect(mail({ to: "", cc: [], bcc: null })).toBe(true);
});

it("leaves alone what can be sent, and what only looks like it", () => {
  expect(mail({ to: "class-3b@school.example" })).toBe(false);
  expect(mail({ to: [], bcc: ["class-3b@school.example"] }), "a hidden copy is enough").toBe(false);
  expect(mail({ to: "", thread_id: "t-1" }), "an answer goes to whoever is in there").toBe(false);
  expect(mail({ to: "" }, "create_draft"), "a draft may lack it").toBe(false);
  expect(mail({}), "another name for it, which hz can't know").toBe(false);
  expect(lacksRecipient({ module: "org", operation: "list", arguments: { from: "2026-03-04", to: "" } })).toBe(false);
});

it("knows whether the card says all that would be sent", () => {
  const value = (name: string, text: string, own = false) => ({ name, value: text, own, guessed: false });
  const values = [value("Title", "Dentist"), value("Guests (2)", "Ada\nBen"), value("Private", "Yes")];
  const given = { title: "Dentist", guests: ["Ada", "Ben"], private: true };
  expect(saysAll({ values, arguments: given })).toBe(true);
  expect(saysAll({ values, arguments: { ...given, location: "" } }), "a field left empty").toBe(false);
  expect(saysAll({ values, arguments: { ...given, title: "Den\u202etist" } }), "a character nobody sees").toBe(false);
  expect(saysAll({ values, arguments: { ...given, repeat: { every: "week" } } }), "a value of many parts").toBe(false);
});
