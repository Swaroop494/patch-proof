import type { CheckId } from "./types";

export type MarkId = CheckId | "approver";

const TILE = "M20 1h24a19 19 0 0 1 19 19v24a19 19 0 0 1-19 19H20A19 19 0 0 1 1 44V20A19 19 0 0 1 20 1z";
/** The sign of one check, drawn in a 64 unit square. */
interface MarkShape { fill: string; lines?: { d: string; w: number }[] }

const MARKS: Record<MarkId, MarkShape> = {
  // A column, still standing: nothing that held the code up was taken away
  integrity: {
    fill: "M18 14h28v5.5H18zM22 21.5h20v3H22zM23.5 27h4.5v16h-4.5zM29.8 27h4.5v16h-4.5zM36 27h4.5v16H36zM21.5 45h21v3h-21zM17 50h30v5H17z",
  },
  // An hourglass, turned again and again: fails before, passes after, every time
  reproduction: {
    fill: "M18 13h28v5H18zM18 42.5h28v5H18zM21.5 20h21c0 6-4.5 8-8 10.3 3.500 2.300 8 4.200 8 10.200h-21c0-6 4.500-7.900 8-10.200-3.500-2.300-8-4.300-8-10.300z",
  },
  // A tally of five: the whole suite, counted
  existing_tests: {
    fill: "M16.500 16h5v32h-5zM25.200 16h5v32h-5zM33.900 16h5v32h-5zM42.600 16h5v32h-5z",
    lines: [{ d: "M11 43L53 21", w: 5 }],
  },
  // One trace and its exact echo: old and new code answer alike
  replay: {
    fill: "",
    lines: [
      { d: "M13 26h7l4-9 7 15 5-10 3 4h12", w: 4.4 },
      { d: "M13 43h7l4-9 7 15 5-10 3 4h12", w: 4.4 },
    ],
  },
  // Scales: no stock below zero, no order charged twice
  business_rules: {
    fill: "M29.700 15h4.600v30h-4.600zM14 19.500h36v4H14zM22 45h20v4.500H22zM10.500 34.500h17a8.500 7.500 0 0 1-17 0zM36.500 34.500h17a8.500 7.500 0 0 1-17 0z",
    lines: [{ d: "M12 35l7-13 7 13M38 35l7-13 7 13", w: 2 }],
  },
  // A gauge, needle inside the limit
  performance: {
    fill: "M27.800 43L20 24.500 35.600 37.800zM32 35.500a5.500 5.500 0 1 0 0 11a5.500 5.500 0 1 0 0-11z",
    lines: [{ d: "M13.500 42a18.500 18.500 0 0 1 37 0", w: 4.600 }, { d: "M14 50h36", w: 3.600 }],
  },
  // A beetle with one wing broken on purpose: the tests have to notice
  mutation: {
    fill: "M25 20.500a7 7 0 0 1 14 0zM30.500 23v26c-7.500-1-11.500-7-11.500-13.500 0-6 3-11 6-12.500zM33.500 23h5.500c2.600 1.300 4.600 4 5.500 7.700L33.500 34.800zM36 38.300l11-4c.300 7.500-4 13.700-11 14.700z",
    lines: [{ d: "M21 27l-5.500-4.500M19 35.500h-7.500M21 42l-3 3.500M43 27l5.500-4.500M47 37h6", w: 3 }],
  },
  // An open hand: a person agreed
  approver: {
    fill: "M20 33h24.200v6c0 8.500-5 14-12.100 14S20 47.500 20 39z",
    lines: [{ d: "M22.700 36V22.500M29 36V17.500M35.300 36V18.500M41.500 36V23.500M22.500 42L14.800 33.500", w: 5.2 }],
  },
};

export type MarkState = "blank" | "running" | "passed" | "failed" | "skipped";

/** Decorative unless `label` is given: the text beside a mark normally says what it is. */
export function Mark({ id, state = "passed", size = 24, label }: { id: MarkId; state?: MarkState; size?: number; label?: string }) {
  const { fill, lines } = MARKS[id];
  return (
    <svg className={`mark mark-${state}`} viewBox="-1 -1 66 66" width={size} height={size}
      role={label ? "img" : undefined} aria-label={label} aria-hidden={label ? undefined : true}>
      <path className="mark-frame" d={TILE} />
      <g className="mark-figure">
        <path d={fill} />
        {lines?.map((l) => <path key={l.d} className="mark-line" d={l.d} strokeWidth={l.w} />)}
      </g>
    </svg>
  );
}
