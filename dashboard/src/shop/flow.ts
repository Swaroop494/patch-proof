import { Vector3 } from "three";

/* The running shop behind the landing page: where services stand, how requests travel, what each stop shows. */

export type ServiceId = "orders" | "catalog" | "inventory" | "payments" | "provider";
export const AT: Record<ServiceId, [number, number]> = { orders: [0, 0], catalog: [-7, -3.5], inventory: [-4.5, 5], payments: [6.5, 0.5], provider: [12, -6.5] };
/** How far in front of the old payments service its patched copy is tested. */
const TWIN_Z = 6;

/** For every source file, the mean line length of each five lines. Read from shop/ by vite.config.ts. */
declare const __SHOP_FILES__: Record<ServiceId, number[][]>;
export interface FileBlock { widths: number[]; x: number; z: number; h: number }
export const FILES = Object.fromEntries(Object.entries(__SHOP_FILES__).map(([id, files]) => {
  const cols = Math.ceil(Math.sqrt(files.length)), rows = Math.ceil(files.length / cols);
  return [id, files.map((widths, i): FileBlock => ({
    widths, h: 0.7 + Math.min(3.1, widths.length / 9.6),
    x: ((i % cols) - (cols - 1) / 2) * 1.12, z: (Math.floor(i / cols) - (rows - 1) / 2) * 1.12,
  }))];
})) as Record<ServiceId, FileBlock[]>;

type Route = "old" | "new" | "provider";
const EDGES: { a: [number, number]; b: [number, number]; n: number; bend: number; to?: Route }[] = [
  { a: [-1, 17], b: AT.orders, n: 12, bend: 1 },
  { a: AT.orders, b: AT.catalog, n: 9, bend: -1 },
  { a: AT.orders, b: AT.inventory, n: 8, bend: 1 },
  { a: AT.orders, b: AT.payments, n: 11, bend: -0.8, to: "old" },
  { a: AT.orders, b: [AT.payments[0], AT.payments[1] + TWIN_Z], n: 11, bend: 1, to: "new" },
  { a: AT.payments, b: AT.provider, n: 7, bend: 1, to: "provider" },
];
export const REQUESTS = EDGES.reduce((n, e) => n + e.n, 0);

function along(e: (typeof EDGES)[number], t: number, out: Vector3) {
  const [ax, az] = e.a, [bx, bz] = e.b, length = Math.hypot(bx - ax, bz - az), u = 1 - t;
  const mx = (ax + bx) / 2 - ((bz - az) / length) * e.bend * 1.6, mz = (az + bz) / 2 + ((bx - ax) / length) * e.bend * 1.6;
  return out.set(u * u * ax + 2 * u * t * mx + t * t * bx, 0, u * u * az + 2 * u * t * mz + t * t * bz);
}
export const PATHS = EDGES.map((e) => ({ to: e.to, points: Array.from({ length: 33 }, (_, i) => along(e, i / 32, new Vector3())) }));

/** Camera position and aim at each of the six stops, then once the fix is live. */
export const CAMERAS = [
  [-11, 9, 23, 1, -1.2, 1], [1, 17, 19, 2, 0, 0], [11.5, 5.4, 12.5, 6, 1.3, 0.3],
  [8.2, 2.6, 6.2, 6.5, 1.7, 0.5], [17, 9, 16, 6.2, 0.6, 3.4], [14, 8, 19, 5, 0.6, 2], [-10, 10, 21, 2, 0, -0.5],
];

export const ramp = (x: number, from: number, to: number) => {
  const t = Math.min(1, Math.max(0, (x - from) / (to - from)));
  return t * t * (3 - 2 * t);
};
/** Scroll place to story place: lingers at every stop and glides between them. */
export const settle = (s: number) => Math.floor(s) + ramp(s % 1, 0.15, 0.85);

/** What the scene shows at story place `p` (0 to 5) with the fix `live` (0 to 1). */
export function sceneAt(p: number, live: number) {
  return {
    fail: ramp(p, 1.35, 1.9) * (1 - ramp(live, 0, 0.4)),
    close: ramp(p, 2.5, 2.95) * (1 - ramp(p, 3.1, 3.5)),
    twin: ramp(p, 3.3, 3.95),
    twinZ: TWIN_Z * (1 - ramp(live, 0.35, 0.8)),
    testing: ramp(p, 3.6, 4),
    oldSeen: 1 - ramp(live, 0, 0.35),
    live,
  };
}
export type SceneState = ReturnType<typeof sceneAt>;

export type Tone = "ordinary" | "failing" | "patched";
/** Places every request in flight. Requests to payments queue up while it is failing. */
export function requests(s: SceneState, time: number, draw: (i: number, at: Vector3, next: Vector3, size: number, tone: Tone) => void) {
  const at = new Vector3(), next = new Vector3(), held = s.fail * (1 - s.testing);
  let i = 0;
  for (const [n, e] of EDGES.entries()) for (let k = 0; k < e.n; k++, i++) {
    const free = (k / e.n + time * 0.11 + n * 0.37) % 1;
    const t = e.to === "old" ? free + (0.74 - k * 0.055 - free) * held : free;
    along(e, t, at);
    along(e, t + 0.01, next);
    if (e.to === "new") { const back = (s.twinZ - TWIN_Z) * t; at.z += back; next.z += back; }
    const size = e.to === "old" ? s.oldSeen : e.to === "new" ? s.testing : e.to === "provider" ? 1 - held : 1;
    const tone = e.to === "new" && s.live < 0.97 ? "patched" : e.to === "old" && s.fail > 0.3 && t > 0.15 ? "failing" : "ordinary";
    draw(i, at, next, size * Math.min(1, t * 12, (1 - t) * 12), tone);
  }
}
