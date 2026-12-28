import { describe, expect, it } from "vitest";
import { plainText } from "./plainText";
import { mailLink, readDraft, readNumbers } from "./read";

describe("a draft", () => {
  it("takes the fields in front, and nothing that stands in the letter itself", () => {
    expect(readDraft("To: anna@example.com\nSubject: The heating\n\nHello,\nTo: be clear, it is cold.\n")).toEqual({
      to: "anna@example.com",
      about: "The heating",
      text: "Hello,\nTo: be clear, it is cold.",
    });
    expect(readDraft("Happy birthday!")).toEqual({ to: "", about: "", text: "Happy birthday!" });
  });

  it("opens a letter in the mail app only with addresses, and lets no text add a field of its own", () => {
    expect(mailLink({ to: "", about: "", text: "Hi" })).toBeNull();
    expect(mailLink({ to: "a@example.com?bcc=x@example.com", about: "A&bcc=y@example.com", text: "1\n2" })).toBe(
      "mailto:?subject=A%26bcc%3Dy%40example.com&body=1%0D%0A2",
    );
    expect(mailLink({ to: "a@example.com, b@example.com", about: "", text: "" })).toBe(
      "mailto:a@example.com,b@example.com?",
    );
  });
});

describe("numbers", () => {
  it("reads a line for each, with the title and the unit where they stand", () => {
    expect(readNumbers("title: Sleep\nMon: 7.5 h\nTue: 6 h")).toEqual({
      title: "Sleep",
      unit: "h",
      points: [
        { label: "Mon", value: 7.5 },
        { label: "Tue", value: 6 },
      ],
    });
  });

  it.each([
    ["1,234.5", 1234.5],
    ["1.234,5", 1234.5],
    ["7,5", 7.5],
    ["12,000", 12000],
    ["1 200", 1200],
    ["-3", -3],
  ])("reads %s as %d", (text, value) => {
    expect(readNumbers(`a: ${text}\nb: 1`)?.points[0]?.value).toBe(value);
  });

  it("is no chart when a line is none, when there is one number only, or far too many", () => {
    expect(readNumbers("Mon: 7\nI don't know the rest")).toBeNull();
    expect(readNumbers("Mon: 7")).toBeNull();
    expect(readNumbers(Array.from({ length: 401 }, (_, at) => `${at}: 1`).join("\n"))).toBeNull();
  });

  it("waits for the end of a line that is still being written", () => {
    expect(readNumbers("Mon: 7\nTue: 1", true)?.points).toEqual([{ label: "Mon", value: 7 }]);
  });
});

it("copies an answer as words: no signs of Markdown, but code and its stars as they are", () => {
  expect(
    plainText(
      "## Plan\n\n**Two** things, see [the shop](https://example.com/a):\n\n- [ ] milk\n- [x] bread\n* eggs\n\n```sh\nls **/*.md\n```\n\n```draft\nTo: a@example.com\n\nHello\n```",
    ),
  ).toBe(
    "Plan\n\nTwo things, see the shop (https://example.com/a):\n\n☐ milk\n☑ bread\n- eggs\n\nls **/*.md\n\nTo: a@example.com\n\nHello",
  );
});
