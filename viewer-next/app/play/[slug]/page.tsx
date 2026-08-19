"use client";
/** Страница игры: iframe на статику + карточка. */

import { useEffect, useState } from "react";
import { useParams } from "next/navigation";
import { apiBase } from "@/lib/api";

export default function Play() {
  const { slug } = useParams<{ slug: string }>();
  const [card, setCard] = useState<Record<string, string> | null>(null);

  useEffect(() => {
    fetch(apiBase() + "/public/catalog").then((r) => r.json())
      .then((cat) => setCard(cat.find((c: { slug: string }) => c.slug === slug) ?? null));
  }, [slug]);

  return (
    <div style={{ height: "100vh", display: "flex", flexDirection: "column" }}>
      <div style={{ padding: "8px 14px", borderBottom: "1px solid var(--border)",
                    display: "flex", gap: 12, alignItems: "baseline" }}>
        <a href="/arcade">← каталог</a>
        <b style={{ fontSize: 16 }}>{card?.emoji} {card?.title ?? slug}</b>
        <span className="badge">{card?.tagline}</span>
        {card?.controls && <span className="badge" style={{ marginLeft: "auto" }}>🎮 {card.controls}</span>}
      </div>
      <iframe src={`${apiBase()}/games/${slug}/`}
              style={{ flex: 1, border: 0, background: "#000" }} />
      {card?.description && (
        <div style={{ padding: "8px 14px", color: "var(--dim)",
                      borderTop: "1px solid var(--border)" }}>{card.description}</div>
      )}
    </div>
  );
}
