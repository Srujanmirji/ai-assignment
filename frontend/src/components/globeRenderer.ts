import {
  AmbientLight, BufferGeometry, Color, DirectionalLight, Float32BufferAttribute, Group,
  Line, LineBasicMaterial, Mesh, MeshStandardMaterial, OrthographicCamera, Points,
  PointsMaterial, Scene, SphereGeometry, Vector3, WebGLRenderer,
} from "three";
import { globeRadius, landPoints, orbitPoint, spherePoint } from "./globeMap";

export function animateGlobe(canvas: HTMLCanvasElement) {
  const context = canvas.getContext("webgl2", { alpha: true, antialias: true, powerPreference: "low-power" });
  if (!context) return;
  const renderer = new WebGLRenderer({ canvas, context, alpha: true, antialias: true });
  renderer.setPixelRatio(Math.min(devicePixelRatio, 1.5));
  const scene = new Scene();
  const camera = new OrthographicCamera(-2.28, 2.28, 2.28, -2.28, .1, 30);
  camera.position.z = 8;
  const world = new Group();
  scene.add(world);
  world.add(new Mesh(new SphereGeometry(globeRadius, 48, 32), new MeshStandardMaterial({
    color: "#1c2528", metalness: .34, roughness: .56,
  })));
  scene.add(new AmbientLight("#87999c", .67));
  const light = new DirectionalLight("#cfedf4", 2.5);
  light.position.set(-3, 4, 4);
  scene.add(light);
  const edgeLight = new DirectionalLight("#ff782b", 1.5);
  edgeLight.position.set(4, -3, -1);
  scene.add(edgeLight);

  const cool = new Color("#9aafb2"), warm = new Color("#ff8d42");
  const positions: number[] = [], colors: number[] = [];
  for (const { x, y, z, glow } of landPoints) {
    positions.push(x, y, z);
    const color = cool.clone().lerp(warm, glow).multiplyScalar(.67 + glow * .37);
    colors.push(color.r, color.g, color.b);
  }
  const pointGeometry = new BufferGeometry();
  pointGeometry.setAttribute("position", new Float32BufferAttribute(positions, 3));
  pointGeometry.setAttribute("color", new Float32BufferAttribute(colors, 3));
  world.add(new Points(pointGeometry, new PointsMaterial({ size: 1.65, sizeAttenuation: false, vertexColors: true, opacity: .92, transparent: true })));

  function line(points: [number, number, number][], color: string, opacity: number) {
    const geometry = new BufferGeometry().setFromPoints(points.map((point) => new Vector3(...point)));
    return new Line(geometry, new LineBasicMaterial({ color, opacity, transparent: true }));
  }
  for (let lat = -60; lat <= 60; lat += 20) {
    world.add(line(Array.from({ length: 121 }, (_, i) => spherePoint(i * 3, lat, globeRadius + .004)), "#708589", .23));
  }
  for (let lon = 0; lon < 360; lon += 24) {
    world.add(line(Array.from({ length: 61 }, (_, i) => spherePoint(lon, -90 + i * 3, globeRadius + .004)), "#708589", .23));
  }
  scene.add(line(Array.from({ length: 241 }, (_, i) => orbitPoint(i / 240 * Math.PI * 2)), "#ff8135", .83));
  const trace = line(Array.from({ length: 61 }, (_, i) => spherePoint(-95 + i * 3, 3, globeRadius + .012)), "#ffae68", .53);
  world.add(trace);

  let intersects = false, paused = false, running = false, lastTime = 0, rotation = 0;
  let targetX = 0, targetY = 0, pointerX = 0, pointerY = 0;
  const box = canvas.parentElement!;
  const observation = new IntersectionObserver(([entry]) => {
    intersects = entry.isIntersecting;
    syncAnimation();
  });
  observation.observe(box);
  const resize = new ResizeObserver(([entry]) => {
    const width = Math.min(Math.round(entry.contentRect.width), 640);
    if (width > 0) {
      renderer.setSize(width, width, false);
      if (intersects && !document.hidden) renderer.render(scene, camera);
    }
  });
  resize.observe(box);
  function pointer(event: PointerEvent) {
    const rect = box.getBoundingClientRect();
    targetX = (event.clientY - rect.top - rect.height / 2) / rect.height * .31;
    targetY = (event.clientX - rect.left - rect.width / 2) / rect.width * .42;
  }
  function leave() { targetX = 0; targetY = 0; }
  box.addEventListener("pointermove", pointer);
  box.addEventListener("pointerleave", leave);
  function draw(time: number) {
    const delta = Math.min((time - lastTime) / 1000, .05);
    lastTime = time;
    rotation += delta * .14;
    pointerX += (targetX - pointerX) * .07;
    pointerY += (targetY - pointerY) * .07;
    world.rotation.set(.22 + pointerX, rotation + pointerY, -.09);
    trace.position.y = Math.sin(rotation * 3) * .12;
    renderer.render(scene, camera);
  }

  function syncAnimation() {
    const visible = intersects && !document.hidden;
    const shouldRun = visible && !paused;
    if (shouldRun === running) {
      if (visible && !running) renderer.render(scene, camera);
      return;
    }
    running = shouldRun;
    lastTime = 0;
    renderer.setAnimationLoop(running ? draw : null);
  }

  function setPaused(value: boolean) {
    paused = value;
    syncAnimation();
  }

  function dispose() {
    setPaused(true);
    resize.disconnect();
    observation.disconnect();
    document.removeEventListener("visibilitychange", syncAnimation);
    box.removeEventListener("pointermove", pointer);
    box.removeEventListener("pointerleave", leave);
    scene.traverse((object) => {
      if (object instanceof Mesh || object instanceof Line || object instanceof Points) {
        object.geometry.dispose();
        object.material.dispose();
      }
    });
    renderer.dispose();
  }

  document.addEventListener("visibilitychange", syncAnimation);
  return { setPaused, dispose };
}
