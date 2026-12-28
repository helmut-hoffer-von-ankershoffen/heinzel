// The words of a right the person gives: whose jobs may use the connector.
import { render, screen } from "@testing-library/react";
import { expect, it } from "vitest";
import { Providers, queryClient } from "@/app/providers";
import { JobsSwitch } from "./JobsSwitch";

const place = { place: "known:alphaxiv", name: "alphaXiv", by_itself: "no", yes_as: "alphaxiv" } as const;
const shown = (brief: boolean) =>
  render(
    <Providers client={queryClient()}>
      <JobsSwitch place={place} sessionId="s1" heinzel="Helga" brief={brief} />
    </Providers>,
  );

it("names the Heinzel whose jobs may use it", () => {
  shown(false);
  expect(screen.getByRole("switch", { name: "Helga may use it in its jobs" })).not.toBeChecked();
});

it("is only the Heinzel's name where the lines around say what for", () => {
  shown(true);
  expect(screen.getByRole("switch", { name: "Helga" })).toBeInTheDocument();
});
