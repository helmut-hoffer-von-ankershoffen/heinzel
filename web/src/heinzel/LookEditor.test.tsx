// The hat in the look editor: every press there is seen, or the editor says why there is none.
import { fireEvent, render, screen, within } from "@testing-library/react";
import { useState } from "react";
import { describe, expect, it } from "vitest";
import { LookParts, type PartId } from "@/heinzel/LookEditor";
import type { Look } from "@/heinzel/surprise";

let worn: Look;

function Editor({ look: first, part = "hat" }: Readonly<{ look: Look; part?: PartId }>) {
  const [look, setLook] = useState(first);
  worn = look;
  return <LookParts part={part} onPart={() => {}} look={look} onLook={setLook} />;
}

const colours = () => screen.queryByRole("radiogroup", { name: "Hat" });

describe("the hat of the look editor", () => {
  it("is none on a baby, and says so in place of choices that show nothing", () => {
    render(<Editor look={{ age: "baby", build: "regular" }} />);
    expect(screen.getByText("A baby wears no hat yet.")).toBeVisible();
    expect(colours()).toBeNull();
    expect(screen.queryByRole("radio", { name: "Straw hat" })).toBeNull();
  });

  it("comes back with a colour after “No hat”", () => {
    render(<Editor look={{ age: "grown", build: "regular", hat: "red", hat_kind: "straw" }} />);
    fireEvent.click(screen.getByRole("radio", { name: "No hat" }));
    expect(worn.hat_kind).toBe("none");
    fireEvent.click(within(colours() as HTMLElement).getByRole("radio", { name: "Blue" }));
    expect([worn.hat, worn.hat_kind ?? "pointed"]).toEqual(["blue", "pointed"]);
    expect(screen.getAllByRole("radio", { checked: true }).length).toBeGreaterThan(1);
  });

  it("keeps its kind with another colour", () => {
    render(<Editor look={{ age: "grown", build: "regular", hat_kind: "straw" }} />);
    fireEvent.click(within(colours() as HTMLElement).getByRole("radio", { name: "Teal" }));
    expect([worn.hat, worn.hat_kind]).toEqual(["teal", "straw"]);
  });
});

it("says of hair nobody has chosen that it is as usual, and goes back to that", () => {
  render(<Editor part="hair" look={{ age: "grown", build: "regular" }} />);
  const usual = screen.getByRole("radio", { name: "As usual" });
  expect(usual).toBeChecked();
  fireEvent.click(screen.getByRole("radio", { name: "Brown" }));
  expect(worn.hair).toBe("brown");
  fireEvent.click(usual);
  expect(worn.hair).toBeNull();
});
