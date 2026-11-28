// Known values in a setting's schema become choices, and a stored value that is not among them is never lost (hlhg):
// it is shown and selected, and nothing is saved until the person picks something.
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { SchemaValue } from "./SchemaValue";
import { controlFor, type JsonSchema } from "./settingSchema";

vi.mock("@/api/queries", () => ({
  useCapabilities: () => ({ data: { capabilities: [], adapters: [] } }),
  useInfo: () => ({ data: { modules: [] } }),
}));

const MANY = Array.from({ length: 20 }, (_, index) => `model-${index}`);

const enumSchema: JsonSchema = { type: "string", enum: ["low", "high"], title: "Effort" };
const closed: JsonSchema = { type: "string", "x-options": { source: "values", values: ["alpha", "beta"] } };
const shortFree: JsonSchema = {
  type: "string",
  "x-options": { source: "values", values: ["alpha", "beta"], free: true },
};
const longFree: JsonSchema = {
  type: "string",
  "x-options": { source: "values", values: MANY, labels: { "model-3": "Model three" }, free: true },
};
const words: JsonSchema = {
  type: "array",
  items: { type: "string" },
  "x-options": { source: "values", values: ["Read", "Grep", "Glob"], free: true },
};
const known: JsonSchema = { type: "array", items: { type: "string", enum: ["chat", "mail"] } };

function mount(schema: JsonSchema, value: unknown, label = "Field") {
  const onChange = vi.fn();
  const view = render(<SchemaValue label={label} schema={schema} value={value} disabled={false} onChange={onChange} />);
  return { onChange, ...view };
}

describe("a stored value that is not in the list", () => {
  it.each([
    ["an enum select", enumSchema, "medium"],
    ["closed values", closed, "gone"],
  ])("%s shows it selected and saves nothing", (_, schema, stored) => {
    const { onChange } = mount(schema, stored);
    const select = screen.getByRole("combobox", { name: "Field" });
    expect(select).toHaveValue(stored);
    expect((select as HTMLSelectElement).selectedOptions[0]?.textContent).toContain(stored);
    expect(onChange).not.toHaveBeenCalled();
  });

  it("an enum select still saves a listed pick, and a listed value is selected", async () => {
    const user = userEvent.setup();
    const { onChange } = mount(enumSchema, "medium");
    await user.selectOptions(screen.getByRole("combobox", { name: "Field" }), "high");
    expect(onChange).toHaveBeenCalledWith("high");
    mount(enumSchema, "low", "Other field");
    expect(screen.getByRole("combobox", { name: "Other field" })).toHaveValue("low");
  });

  it("short free values open Other… with the value in it", () => {
    const { onChange } = mount(shortFree, "mine");
    expect(screen.getByRole("textbox", { name: "Field: other" })).toHaveValue("mine");
    expect(onChange).not.toHaveBeenCalled();
  });

  it("a long free list is one searchable field that holds the stored value", async () => {
    const user = userEvent.setup();
    const { onChange } = mount(longFree, "vendor:custom");
    const field = screen.getByRole("combobox", { name: "Field" });
    expect(field).toHaveValue("vendor:custom");
    // Opening and leaving without a pick saves nothing.
    await user.click(field);
    expect(screen.getByRole("listbox", { name: "Field" })).toBeInTheDocument();
    await user.keyboard("{Escape}");
    await user.tab();
    expect(onChange).not.toHaveBeenCalled();
    expect(field).toHaveValue("vendor:custom");
  });

  it("chips keep stored words that are not suggested", () => {
    mount(words, ["Read", "WebFetch"]);
    expect(screen.getByText("WebFetch")).toBeInTheDocument();
    mount(known, ["chat", "pager"], "Known");
    expect(screen.getByRole("checkbox", { name: "pager (not offered)" })).toBeChecked();
  });
});

describe("choosing from known values", () => {
  it("takes a listed value from the long list by its label", async () => {
    const user = userEvent.setup();
    const { onChange } = mount(longFree, "");
    await user.type(screen.getByRole("combobox", { name: "Field" }), "three");
    await user.click(screen.getByRole("option", { name: /Model three/ }));
    expect(onChange).toHaveBeenCalledWith("model-3");
  });

  it("takes a typed value with free entry, on Enter", async () => {
    const user = userEvent.setup();
    const { onChange } = mount(longFree, "model-1");
    const field = screen.getByRole("combobox", { name: "Field" });
    await user.clear(field);
    await user.type(field, "vendor:new{Enter}");
    expect(onChange).toHaveBeenLastCalledWith("vendor:new");
  });

  it("suggests known words for a list, and still takes a new one", async () => {
    const user = userEvent.setup();
    const { onChange } = mount(words, ["Read"]);
    const field = screen.getByRole("combobox", { name: "Add to Field" });
    await user.click(field);
    expect(screen.queryByRole("option", { name: "Read" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("option", { name: "Grep" }));
    expect(onChange).toHaveBeenLastCalledWith(["Read", "Grep"]);
    await user.type(field, "LS{Enter}");
    expect(onChange).toHaveBeenLastCalledWith(["Read", "LS"]);
  });

  it("refuses a typed word when the list is closed", async () => {
    const user = userEvent.setup();
    const many = Array.from({ length: 14 }, (_, index) => `skill-${index}`);
    const schema: JsonSchema = {
      type: "array",
      items: { type: "string" },
      "x-options": { source: "values", values: many },
    };
    const { onChange } = mount(schema, []);
    await user.type(screen.getByRole("combobox", { name: "Add to Field" }), "nope{Enter}");
    expect(onChange).not.toHaveBeenCalled();
  });

  it("switches a short closed list of words on and off", async () => {
    const user = userEvent.setup();
    const { onChange } = mount(known, ["chat"]);
    await user.click(screen.getByRole("checkbox", { name: "mail" }));
    expect(onChange).toHaveBeenLastCalledWith(["chat", "mail"]);
  });

  it("reads list schemas as chips with suggestions", () => {
    expect(controlFor(words)).toEqual({
      kind: "chips",
      suggestions: ["Read", "Grep", "Glob"],
      labels: {},
      free: true,
    });
    expect(controlFor(known)).toMatchObject({ kind: "chips", suggestions: ["chat", "mail"], free: false });
  });

  it("renders text for a source it does not know, so an older app never breaks", () => {
    expect(controlFor({ type: "string", "x-options": { source: "provider" } })).toEqual({ kind: "text" });
    expect(controlFor({ type: "string", "x-options": { source: "something-new" } })).toEqual({ kind: "text" });
  });
});

describe("inside a nested model and a table column", () => {
  it("keeps an unlisted value in a nested model's enum", () => {
    const schema: JsonSchema = {
      type: "object",
      properties: { level: { type: "string", enum: ["a", "b"], title: "Level" } },
    };
    const { onChange } = mount(schema, { level: "z" });
    expect(screen.getByRole("combobox", { name: "Level" })).toHaveValue("z");
    expect(onChange).not.toHaveBeenCalled();
  });

  it("keeps an unlisted value in a table column", () => {
    const schema: JsonSchema = {
      type: "array",
      items: {
        type: "object",
        required: ["name"],
        properties: {
          name: { type: "string", title: "Name" },
          kind: { type: "string", enum: ["a", "b"], title: "Kind" },
        },
      },
    };
    const { onChange } = mount(schema, [{ name: "one", kind: "z" }]);
    expect(screen.getByRole("combobox", { name: "Kind (one)" })).toHaveValue("z");
    expect(onChange).not.toHaveBeenCalled();
  });
});
