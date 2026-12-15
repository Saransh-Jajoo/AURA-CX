"use client";

import React, { useRef } from "react";
import type { ClusterData } from "@/lib/types";

const PALETTE = [
  "#818CF8", "#A78BFA", "#2DD4BF", "#34D399",
  "#FBBF24", "#38BDF8", "#F472B6", "#6EE7B7",
];
const ANOMALY_COLOR = "#FB7185";

export function Cluster2DFallback({ clusters }: { clusters: ClusterData[] }) {
  const canvasRef = useRef<HTMLCanvasElement>(null);

  React.useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const dpr = window.devicePixelRatio || 1;
    const rect = canvas.getBoundingClientRect();
    canvas.width = rect.width * dpr;
    canvas.height = rect.height * dpr;
    ctx.scale(dpr, dpr);
    ctx.clearRect(0, 0, rect.width, rect.height);

    const xs = clusters.map((c) => c.x);
    const ys = clusters.map((c) => c.y);
    const minX = Math.min(...xs) - 1;
    const maxX = Math.max(...xs) + 1;
    const minY = Math.min(...ys) - 1;
    const maxY = Math.max(...ys) + 1;

    const scaleX = (v: number) => ((v - minX) / (maxX - minX)) * (rect.width - 60) + 30;
    const scaleY = (v: number) => ((v - minY) / (maxY - minY)) * (rect.height - 60) + 30;

    clusters.forEach((cluster, ci) => {
      const cx = scaleX(cluster.x);
      const cy = scaleY(cluster.y);
      const r = Math.max(Math.sqrt(cluster.size) * 1.5, 8);
      const color = cluster.is_anomaly ? ANOMALY_COLOR : PALETTE[ci % PALETTE.length];

      const grad = ctx.createRadialGradient(cx, cy, 0, cx, cy, r * 2.5);
      grad.addColorStop(0, color + "30");
      grad.addColorStop(1, color + "00");
      ctx.beginPath();
      ctx.arc(cx, cy, r * 2.5, 0, Math.PI * 2);
      ctx.fillStyle = grad;
      ctx.fill();

      ctx.beginPath();
      ctx.arc(cx, cy, r, 0, Math.PI * 2);
      ctx.fillStyle = color + "90";
      ctx.fill();
      ctx.strokeStyle = color;
      ctx.lineWidth = 1.5;
      ctx.stroke();

      const style = getComputedStyle(document.documentElement);
      ctx.fillStyle = style.getPropertyValue("--text-muted").trim() || "#71717A";
      ctx.font = "10px Inter, sans-serif";
      ctx.textAlign = "center";
      ctx.fillText(cluster.label, cx, cy + r + 14);
    });
  }, [clusters]);

  return (
    <canvas
      ref={canvasRef}
      className="w-full h-[400px] rounded-[var(--radius-lg)]"
      style={{ background: "transparent" }}
    />
  );
}