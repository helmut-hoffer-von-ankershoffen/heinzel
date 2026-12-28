import { expect, it } from "vitest";
import config from "../../vite.config";
import { mermaidLicenses } from "./workerLicenses";

it("lists Mermaid's license and what it took from others, for the build leaves workers out", () => {
  const said = mermaidLicenses();
  for (const words of ["(MIT)", "Knut Sveidqvist", "Mike Bostock", "sanitize-url"]) expect(said).toContain(words);
  expect(JSON.stringify(config)).toContain("hz-worker-licenses");
});
