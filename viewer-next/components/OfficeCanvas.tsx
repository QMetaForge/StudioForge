"use client";
/** Canvas 2D renderer. The ONLY pixel-aware layer.
 *  three.js migration: implement IRenderer with a WebGL scene mapping world
 *  (x, y) -> (x, 0, y) on the XZ plane + OrthographicCamera; Sim unchanged. */

import { useEffect, useRef } from "react";
import { Sim } from "@/lib/sim";

export interface IRenderer {
  resize(): void;
  draw(sim: Sim): void;
  dispose(): void;
}

class Canvas2DRenderer implements IRenderer {
  private cx: CanvasRenderingContext2D;
  private scale = 1;
  private off = { x: 0, y: 0 };
  private onResize = () => this.resize();

  constructor(private cv: HTMLCanvasElement, private sim: Sim) {
    this.cx = cv.getContext("2d")!;
    addEventListener("resize", this.onResize);
    this.resize();
  }
  dispose() { removeEventListener("resize", this.onResize); }
  resize() {
    const parent = this.cv.parentElement!;
    this.cv.width = parent.clientWidth * devicePixelRatio;
    this.cv.height = parent.clientHeight * devicePixelRatio;
    const sx = this.cv.width / this.sim.size.w, sy = this.cv.height / this.sim.size.h;
    this.scale = Math.min(sx, sy);
    this.off = {
      x: (this.cv.width - this.sim.size.w * this.scale) / 2,
      y: (this.cv.height - this.sim.size.h * this.scale) / 2,
    };
  }
  private s(p: { x: number; y: number }) {
    return { x: this.off.x + p.x * this.scale, y: this.off.y + p.y * this.scale };
  }
  draw(sim: Sim) {
    const g = this.cx, u = this.scale;
    g.fillStyle = "#101418"; g.fillRect(0, 0, this.cv.width, this.cv.height);
    for (const r of sim.rooms.values()) {
      const p = this.s(r);
      g.fillStyle = r.done ? "#12331f" : r.active ? "#1a2733" : "#161b21";
      g.strokeStyle = r.active ? "#4fc3f7" : "#2c3540";
      g.lineWidth = Math.max(1, u * 0.08);
      g.fillRect(p.x, p.y, r.w * u, r.h * u);
      g.strokeRect(p.x, p.y, r.w * u, r.h * u);
      g.fillStyle = "#90a4ae"; g.font = `${u * 0.55}px ui-monospace`;
      g.fillText((r.done ? "✅ " : "") + r.id, p.x + u * 0.3, p.y + u * 0.8);
    }
    g.font = `${u * 0.5}px ui-monospace`; g.fillStyle = "#607d8b";
    for (const st of Object.values(sim.stations)) {
      const p = this.s(st); g.fillText(st.label, p.x, p.y);
    }
    for (const a of sim.agents.values()) {
      const p = this.s(a.pos);
      const bob = a.state === "work" ? Math.sin(sim.t * 8 + p.x) * u * 0.06 : 0;
      g.font = `${u * 1.1}px serif`; g.fillText(a.emoji, p.x - u * 0.5, p.y + bob);
      g.font = `${u * 0.42}px ui-monospace`; g.fillStyle = "#78909c";
      g.fillText(a.id, p.x - u * 0.9, p.y + u * 0.7);
      g.fillStyle = "#607d8b";
      if (a.state === "work") {
        g.fillText(".".repeat(1 + Math.floor(sim.t * 3) % 3), p.x + u * 0.6, p.y - u * 0.5);
      }
      if (a.bubble) {
        g.fillStyle = "#eceff1";
        g.fillText(a.bubble, p.x - u * 0.5, p.y - u * 0.9);
        g.fillStyle = "#607d8b";
      }
    }
  }
}

export default function OfficeCanvas({ sim }: { sim: Sim }) {
  const ref = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const renderer: IRenderer = new Canvas2DRenderer(ref.current!, sim);
    let raf = 0, last = performance.now();
    const loop = (now: number) => {
      sim.update(Math.min((now - last) / 1000, 0.1));
      last = now;
      renderer.draw(sim);
      raf = requestAnimationFrame(loop);
    };
    raf = requestAnimationFrame(loop);
    return () => { cancelAnimationFrame(raf); renderer.dispose(); };
  }, [sim]);
  return <canvas ref={ref} style={{ display: "block", width: "100%", height: "100%" }} />;
}
