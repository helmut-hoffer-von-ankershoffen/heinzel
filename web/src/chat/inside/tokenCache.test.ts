// The numbers of the token cache: their parts add up, and little is never rounded to nothing or to all.
import { expect, it } from "vitest";
import { kilo } from "./room";
import { cacheParts, cachePercent } from "./tokenCache";

const of = (cached: number, fresh: number) => ({ cached, fresh });
const amount = (said: string) =>
  Number.parseFloat(said) * (said.endsWith("M") ? 1_000_000 : said.endsWith("K") ? 1000 : 1);

it("says all or nothing only where it is so", () => {
  expect(cachePercent(of(63_600, 500))).toBe("99%");
  expect(cachePercent(of(99_600, 400))).toBe("99%");
  expect(cachePercent(of(999_999, 1))).toBe("99%");
  expect(cachePercent(of(500, 0))).toBe("100%");
  expect(cachePercent(of(3, 9000))).toBe("<1%");
  expect(cachePercent(of(0, 9000))).toBe("0%");
  expect(cachePercent(of(9600, 40_400))).toBe("19%");
});

it("tells both parts so that they are the sum above them", () => {
  expect(cacheParts(of(63_620, 480))).toEqual({ cached: "63.6K", fresh: "0.5K" });
  expect(cacheParts(of(9600, 40_400))).toEqual({ cached: "9.6K", fresh: "40.4K" });
  expect(cacheParts(of(600, 40))).toEqual({ cached: "600", fresh: "40" });
  expect(cacheParts(of(64_000, 3))).toEqual({ cached: "64K", fresh: "3" });
  expect(cacheParts(of(0, 64_100))).toEqual({ cached: "0", fresh: "64.1K" });
  expect(cacheParts(of(1_160_000, 40_000))).toEqual({ cached: "1.2M", fresh: "40K" });
  for (let cached = 0; cached < 130_000; cached += 977)
    for (const fresh of [1, 49, 50, 149, 150, 489, 999, 1050, 12_345, 66_666]) {
      const [said, all] = [cacheParts(of(cached, fresh)), kilo(cached + fresh)];
      expect(kilo(amount(said.cached) + amount(said.fresh)), `${cached} and ${fresh}`).toBe(all);
    }
});
