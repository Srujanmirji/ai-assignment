import { globeRadius, landPoints, orbitPoint } from "./globeMap";

export function drawStaticGlobe(canvas: HTMLCanvasElement) {
  const ctx = canvas.getContext("2d");
  if (!ctx) return;
  const size = canvas.width, mid = size / 2, scale = size / 4.55;
  const radius = globeRadius * scale;
  const sea = ctx.createRadialGradient(mid - radius * .42, mid - radius * .56, 0, mid, mid, radius);
  sea.addColorStop(0, "#35444a");
  sea.addColorStop(.7, "#131b1e");
  sea.addColorStop(1, "#0a0d10");
  ctx.clearRect(0, 0, size, size);
  ctx.beginPath();
  ctx.arc(mid, mid, radius, 0, Math.PI * 2);
  ctx.fillStyle = sea;
  ctx.fill();
  ctx.strokeStyle = "#4a585b";
  ctx.stroke();
  for (const { x, y, z, glow } of landPoints) {
    if (z < 0) continue;
    const light = .35 + z / globeRadius * .55;
    ctx.fillStyle = glow > .13 ? `rgba(255,${Math.round(118 + glow * 43)},42,${light})` : `rgba(155,176,182,${light})`;
    ctx.fillRect(mid + x * scale, mid - y * scale, 1.65, 1.65);
  }
  for (const segment of [0, 1]) {
    ctx.beginPath();
    for (let i = 0; i <= 110; i++) {
      const [x, y] = orbitPoint((segment + i / 110) * Math.PI);
      const px = mid + x * scale, py = mid - y * scale;
      if (!i) ctx.moveTo(px, py);
      else ctx.lineTo(px, py);
    }
    ctx.strokeStyle = segment ? "#7a4729" : "#ff893a";
    ctx.stroke();
  }
}
