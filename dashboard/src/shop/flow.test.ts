import { expect, test } from "vitest";
import { FILES, REQUESTS, requests, sceneAt, settle, type Tone } from "./flow";

test("the story rests on every stop and never runs backwards", () => {
  for (let i = 0; i <= 5; i++) expect(settle(i)).toBe(i);
  const places = Array.from({ length: 501 }, (_, i) => settle(i / 100));
  expect(places.every((p, i) => !i || p >= places[i - 1])).toBe(true);
});

test("every service is drawn from its real files", () => {
  for (const files of Object.values(FILES)) expect(files.length).toBeGreaterThan(0);
});

test("requests fail only while payments is broken, and nothing uses the old service once the fix is live", () => {
  const tones = (p: number, live: number) => {
    const seen: [Tone, number][] = [];
    requests(sceneAt(p, live), 3, (_, __, ___, size, tone) => seen.push([tone, size]));
    expect(seen).toHaveLength(REQUESTS);
    return new Set(seen.filter(([, size]) => size > 0).map(([tone]) => tone));
  };
  expect(tones(1, 0)).toEqual(new Set(["ordinary"]));
  expect(tones(2, 0)).toContain("failing");
  expect(tones(4, 0)).toEqual(new Set(["ordinary", "failing", "patched"]));
  expect(tones(5, 1)).toEqual(new Set(["ordinary"]));
});
