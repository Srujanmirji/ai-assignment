import { useEffect, useRef } from "react";

export function Terrain() {
  const canvas = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const element = canvas.current;
    const ctx = element?.getContext("2d");
    if (!element || !ctx) return;
    const observer = new ResizeObserver(([entry]) => {
      const { width, height } = entry.contentRect;
      const resolution = Math.min(devicePixelRatio, 1.5);
      element.width = width * resolution;
      element.height = height * resolution;
      ctx.scale(resolution, resolution);
      const columns = 101, rows = 23;
      const grid = Array.from({ length: rows }, (_, row) => Array.from({ length: columns }, (_, col) => {
        const x = col / (columns - 1), z = row / (rows - 1);
        const ridge = Math.exp(-((x - .15) ** 2 / .004)) * .70
          + Math.exp(-((x - .61) ** 2 / .009)) * .52
          + Math.exp(-((x - .88) ** 2 / .005)) * .22;
        const noise = Math.sin(col * 1.73 + row * 3.1) * .018 + Math.sin(col * .37 + row * .76) * .035;
        const elevation = ridge * Math.exp(-((z - .35) ** 2 / .075)) + noise;
        return [(x - .5) * width * (1 + .31 * z) + width / 2, height * (.43 + z * .78 - elevation)];
      }));
      function edge(a: number[], b: number[], color: string) {
        ctx!.strokeStyle = color;
        ctx!.beginPath();
        ctx!.moveTo(a[0], a[1]);
        ctx!.lineTo(b[0], b[1]);
        ctx!.stroke();
      }
      grid.forEach((line, row) => line.forEach((point, col) => {
        const hot = row === 8 && ((col > 13 && col < 25) || (col > 60 && col < 72));
        if (col) edge(line[col - 1], point, hot ? "#a6502499" : "#4b656435");
        if (row) edge(grid[row - 1][col], point, "#465e6028");
      }));
    });
    observer.observe(element);
    return () => observer.disconnect();
  }, []);
  return <canvas className="terrain" aria-hidden="true" ref={canvas}/>;
}
