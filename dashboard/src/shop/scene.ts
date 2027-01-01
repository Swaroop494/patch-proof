import * as THREE from "three";
import { RoomEnvironment } from "three/addons/environments/RoomEnvironment.js";
import { RoundedBoxGeometry } from "three/addons/geometries/RoundedBoxGeometry.js";
import { gsap, reducedMotion } from "../motion";
import { AT, CAMERAS, FILES, PATHS, REQUESTS, ramp, requests, sceneAt, settle, type ServiceId, type Tone } from "./flow";

const TINT: Record<ServiceId, string> = { orders: "#2f6bff", catalog: "#ff9b2f", inventory: "#14b08a", payments: "#9a4dff", provider: "#7f93a8" };
const TONES: Record<Tone, THREE.Color> = { ordinary: new THREE.Color("#1c3350"), failing: new THREE.Color("#ff3d30"), patched: new THREE.Color("#0fa877") };
const AIR = new THREE.Color("#dfe9f1"), FAULT = new THREE.Color("#ff3d30"), FAULT_GLASS = new THREE.Color("#ff9d92");
const FRAME_MS = 1000 / 61; // a faster screen gets no extra frames: it would only heat the machine

function glowTexture() {
  const c = document.createElement("canvas"), g = c.getContext("2d")!;
  c.width = c.height = 128;
  const r = g.createRadialGradient(64, 64, 0, 64, 64, 64);
  r.addColorStop(0, "#fff"); r.addColorStop(1, "#fff0");
  g.fillStyle = r; g.fillRect(0, 0, 128, 128);
  return new THREE.CanvasTexture(c);
}

/** Glass without a transmission pass, which would draw the scene twice: clear face on, bright at grazing angles. */
function glassMaterial(color: THREE.Color, side: THREE.Side) {
  const m = new THREE.MeshPhysicalMaterial({ color, side, roughness: 0.08, clearcoat: 1, transparent: true, opacity: 0.2, depthWrite: false });
  m.onBeforeCompile = (s) => {
    s.fragmentShader = s.fragmentShader.replace("#include <opaque_fragment>", `
      float rim = pow(1. - abs(dot(normalize(normal), normalize(vViewPosition))), 2.6);
      outgoingLight += vec3(rim * .35);
      diffuseColor.a = clamp(diffuseColor.a + rim * .6 + dot(totalSpecular, vec3(.3)), 0., 1.);
      #include <opaque_fragment>`);
  };
  return m;
}

function service(id: ServiceId, glowMap: THREE.Texture) {
  const files = FILES[id], tint = new THREE.Color(TINT[id]), clear = tint.clone().lerp(new THREE.Color("#fff"), 0.45);
  const span = (k: "x" | "z") => Math.max(...files.map((f) => Math.abs(f[k]))) * 2 + 1.55;
  const tall = Math.max(...files.map((f) => f.h)) + 0.45, shape = new RoundedBoxGeometry(span("x"), tall, span("z"), 4, 0.26);
  const back = new THREE.Mesh(shape, glassMaterial(clear.clone(), THREE.BackSide)), front = new THREE.Mesh(shape, glassMaterial(clear.clone(), THREE.FrontSide));
  back.renderOrder = 1; front.renderOrder = 3;
  back.position.y = front.position.y = tall / 2 + 0.05;

  // Each file is a stack of plates, one for every five lines, as wide as those lines are long
  const plates = files.flatMap((f) => {
    const pitch = (f.h - 0.1) / f.widths.length;
    return f.widths.map((wide, i) => new THREE.Matrix4().compose(
      new THREE.Vector3(f.x, f.h + 0.02 - (i + 0.5) * pitch, f.z), new THREE.Quaternion(),
      new THREE.Vector3(0.34 + Math.min(0.56, wide / 90), pitch * 0.62, 0.8)));
  });
  const core = new THREE.MeshStandardMaterial({ color: tint, roughness: 0.42, transparent: true });
  const stacks = new THREE.InstancedMesh(new THREE.BoxGeometry(), core, plates.length);
  plates.forEach((m, i) => stacks.setMatrixAt(i, m));

  const glow = new THREE.Mesh(new THREE.PlaneGeometry(span("x") * 2.5, span("z") * 2.5).rotateX(-Math.PI / 2),
    new THREE.MeshBasicMaterial({ map: glowMap, color: tint, transparent: true, depthWrite: false }));
  glow.position.set(0.7, 0.01, -0.5);
  const group = new THREE.Group().add(back, front, stacks, glow);
  group.position.set(AT[id][0], 0, AT[id][1]);
  return {
    group,
    top: tall + 0.3,
    show(fault: number, seen: number) {
      for (const { material: m } of [back, front]) {
        m.color.copy(clear).lerp(FAULT_GLASS, fault);
        m.opacity = (0.2 + fault * 0.16) * seen;
        m.roughness = 0.08 + fault * 0.35;
      }
      core.color.copy(tint).lerp(FAULT, fault);
      core.opacity = seen;
      glow.material.color.copy(core.color);
      glow.material.opacity = 0.38 * seen;
      group.visible = seen > 0.01;
      front.castShadow = seen > 0.5;
    },
  };
}

export interface ShopScene { setLive(on: boolean): void; dispose(): void }

/** Draws the shop into `canvas`. `place` says how far the reader has scrolled, 0 to 5; `labels` follow their services. */
export function createShop(canvas: HTMLCanvasElement, labels: HTMLElement, place: () => number, onReady: () => void): ShopScene {
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, powerPreference: "low-power" });
  renderer.setPixelRatio(Math.min(devicePixelRatio, 1.25));
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.autoUpdate = false; // drawn again only when a service moves
  const scene = new THREE.Scene(), camera = new THREE.PerspectiveCamera(33, 1, 0.5, 90);
  scene.background = AIR;
  scene.fog = new THREE.Fog(AIR, 32, 70);
  const pmrem = new THREE.PMREMGenerator(renderer), room = pmrem.fromScene(new RoomEnvironment(), 0.03);
  pmrem.dispose();
  scene.environment = room.texture;
  scene.environmentIntensity = 0.75;
  const sun = new THREE.DirectionalLight("#fff6e6", 2.2);
  sun.position.set(-9, 17, 9);
  sun.castShadow = true;
  sun.shadow.mapSize.set(1024, 1024);
  sun.shadow.radius = 7;
  Object.assign(sun.shadow.camera, { left: -17, right: 17, top: 15, bottom: -15, near: 1, far: 45 });
  const floor = new THREE.Mesh(new THREE.PlaneGeometry(140, 140).rotateX(-Math.PI / 2), new THREE.ShadowMaterial({ color: "#36577c", opacity: 0.17 }));
  floor.receiveShadow = true;
  scene.add(sun, floor);

  const glowMap = glowTexture();
  const services = Object.fromEntries((Object.keys(AT) as ServiceId[]).map((id) => [id, service(id, glowMap)])) as Record<ServiceId, ReturnType<typeof service>>;
  const twin = service("payments", glowMap);
  const all = [...Object.values(services), twin];
  for (const s of all) { s.show(0, 1); scene.add(s.group); }

  const laneMaterial = new THREE.MeshBasicMaterial({ color: "#a9bdce" });
  const lanes = PATHS.map(({ to, points }) => {
    const mesh = new THREE.Mesh(new THREE.TubeGeometry(new THREE.CatmullRomCurve3(points), 48, 0.035, 6), laneMaterial);
    mesh.position.y = 0.05;
    scene.add(mesh);
    return { to, mesh };
  });
  const capsules = new THREE.InstancedMesh(new THREE.CapsuleGeometry(0.11, 0.34, 4, 10).rotateX(Math.PI / 2), new THREE.MeshStandardMaterial({ roughness: 0.3 }), REQUESTS);
  capsules.frustumCulled = false;
  scene.add(capsules);

  const still = reducedMotion(), goal = { live: 0 }, pointer = { x: 0, y: 0 }, lean = { x: 0, y: 0 };
  const tags = [...labels.children] as HTMLElement[], v = new THREE.Vector3(), dummy = new THREE.Object3D();
  let p = settle(place()), time = 0, last = 0, pose = "", ready = false, width = 1, height = 1;

  function frame(now: number) {
    if (now - last < FRAME_MS - 2) return;
    const dt = Math.min(0.05, (now - last) / 1000);
    last = now;
    const target = settle(place());
    p = still ? target : p + (target - p) * (1 - Math.exp(-dt * 4));
    if (!still) time += dt;
    const s = sceneAt(p, goal.live), narrow = width < 820;

    for (const k of ["x", "y"] as const) lean[k] += (pointer[k] - lean[k]) * (1 - Math.exp(-dt * 3));
    const i = Math.min(4, Math.floor(p)), out = ramp(goal.live, 0.45, 1);
    const c = CAMERAS[i].map((from, n) => { const at = from + (CAMERAS[i + 1][n] - from) * (p - i); return at + (CAMERAS[6][n] - at) * out; });
    const sway = still ? 0 : 1 - s.close * 0.8;
    camera.position.set(c[0] + (lean.x * 3 + Math.sin(time * 0.22) * 0.5) * sway, c[1] - lean.y * 1.6 * sway, c[2]);
    camera.position.lerp(v.set(c[3], c[4], c[5]), narrow ? -0.75 : -0.3 - 0.12 * s.close);
    camera.lookAt(c[3], c[4], c[5]);
    camera.aspect = width / height;
    // The words stand above the shop at first and beside it from the third stop on; on a phone, below it
    const beside = ramp(p, 2, 3) * (1 - goal.live * 0.3);
    camera.setViewOffset(width, height, narrow ? 0 : -width * 0.18 * beside, narrow ? height * 0.2 : -height * (0.2 - 0.16 * beside), width, height);
    camera.updateMatrixWorld();

    services.payments.show(s.fail, s.oldSeen);
    twin.show(0, s.twin);
    twin.group.scale.setScalar(0.9 + 0.1 * s.twin);
    twin.group.position.z = AT.payments[1] + s.twinZ;
    const now_ = `${s.twin.toFixed(2)} ${goal.live.toFixed(3)}`;
    if (now_ !== pose) { pose = now_; renderer.shadowMap.needsUpdate = true; }
    for (const l of lanes) l.mesh.visible = l.to !== "new" || (s.twin > 0.5 && goal.live < 0.35);
    requests(s, time, (n, at, next, size, tone) => {
      dummy.position.set(at.x, 0.24, at.z);
      dummy.lookAt(next.x, 0.24, next.z);
      dummy.scale.setScalar(Math.max(1e-4, size));
      dummy.updateMatrix();
      capsules.setMatrixAt(n, dummy.matrix);
      capsules.setColorAt(n, TONES[tone]);
    });
    capsules.instanceMatrix.needsUpdate = true;
    capsules.instanceColor!.needsUpdate = true;
    renderer.render(scene, camera);

    for (const tag of tags) {
      const isTwin = tag.dataset.at === "twin", body = isTwin ? twin : services[tag.dataset.at as ServiceId];
      v.copy(body.group.position).setY(body.top).project(camera);
      const seen = isTwin ? s.twin : tag.dataset.at === "payments" ? s.oldSeen : 1;
      tag.style.opacity = String(seen * (1 - s.close));
      tag.style.transform = `translate(${((v.x + 1) / 2) * width}px, ${((1 - v.y) / 2) * height}px) translate(-50%, -100%)`;
    }
    if (!ready) { ready = true; onReady(); }
  }

  const resize = new ResizeObserver(([e]) => {
    width = e.contentRect.width || 1;
    height = e.contentRect.height || 1;
    renderer.setSize(width, height, false);
  });
  resize.observe(canvas.parentElement!);
  const onPointer = (e: PointerEvent) => { pointer.x = e.clientX / innerWidth - 0.5; pointer.y = e.clientY / innerHeight - 0.5; };
  addEventListener("pointermove", onPointer, { passive: true });
  // Nothing is drawn once the reader has scrolled past
  const seen = new IntersectionObserver(([e]) => renderer.setAnimationLoop(e.isIntersecting ? frame : null));
  seen.observe(canvas);

  return {
    setLive(on) { gsap.to(goal, { live: on ? 1 : 0, duration: still ? 0 : on ? 3 : 0.5, ease: "power2.inOut", overwrite: true }); },
    dispose() {
      gsap.killTweensOf(goal);
      seen.disconnect();
      resize.disconnect();
      removeEventListener("pointermove", onPointer);
      renderer.setAnimationLoop(null);
      scene.traverse((o) => {
        if (o instanceof THREE.Mesh) { o.geometry.dispose(); (o.material as THREE.Material).dispose(); }
        if (o instanceof THREE.InstancedMesh) o.dispose();
      });
      glowMap.dispose();
      room.dispose();
      renderer.dispose();
    },
  };
}
