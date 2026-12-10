import { useEffect, useRef, useState } from "react";
import { Pause, Play } from "lucide-react";
import type { animateGlobe } from "./globeRenderer";
import { drawStaticGlobe } from "./globeFallback";

export default function Globe({ motion }: { motion: boolean }) {
  const fallback = useRef<HTMLCanvasElement>(null);
  const active = useRef<HTMLCanvasElement>(null);
  const renderer = useRef<ReturnType<typeof animateGlobe>>(undefined);
  const paused = useRef(false);
  const [hasAnimation, setHasAnimation] = useState(false);
  const [isPaused, setIsPaused] = useState(false);
  useEffect(() => {
    const still = fallback.current, canvas = active.current;
    if (!still || !canvas) return;
    drawStaticGlobe(still);
    const preference = matchMedia("(prefers-reduced-motion: reduce)");
    let revision = 0;

    function restoreStill() {
      if (canvas) canvas.hidden = true;
      setHasAnimation(false);
    }

    async function update() {
      const attempt = ++revision;
      renderer.current?.dispose();
      renderer.current = undefined;
      restoreStill();
      if (!canvas || !motion || preference.matches || (navigator.hardwareConcurrency || 4) <= 2) return;
      try {
        const { animateGlobe } = await import("./globeRenderer");
        if (attempt !== revision) return;
        const controller = animateGlobe(canvas);
        if (!controller) return;
        renderer.current = controller;
        controller.setPaused(paused.current);
        canvas.hidden = false;
        setHasAnimation(true);
      } catch {
        restoreStill();
      }
    }

    function stopOnContextLoss() {
      renderer.current?.setPaused(true);
      restoreStill();
    }

    canvas.addEventListener("webglcontextlost", stopOnContextLoss);
    preference.addEventListener("change", update);
    void update();
    return () => {
      revision += 1;
      preference.removeEventListener("change", update);
      canvas.removeEventListener("webglcontextlost", stopOnContextLoss);
      renderer.current?.dispose();
      renderer.current = undefined;
      canvas.hidden = true;
    };
  }, [motion]);

  function togglePause() {
    paused.current = !paused.current;
    setIsPaused(paused.current);
    renderer.current?.setPaused(paused.current);
  }

  return <figure className="globe">
    <div className="globe-frame" aria-hidden="true">
      <div className="globe-guide"/>
      <canvas ref={fallback} width={640} height={640}/>
      <canvas ref={active} hidden/>
      <span className="registration top-left"/><span className="registration bottom-right"/>
      <span className="coordinate north">90° N</span><span className="coordinate south">90° S</span>
    </div>
    <figcaption>
      <span>Illustrative globe</span>
      {hasAnimation && <button className="icon-button globe-toggle" type="button"
        aria-label={isPaused ? "Play globe animation" : "Pause globe animation"} onClick={togglePause}>
        {isPaused ? <Play size={15} aria-hidden="true"/> : <Pause size={15} aria-hidden="true"/>}
      </button>}
    </figcaption>
  </figure>;
}
