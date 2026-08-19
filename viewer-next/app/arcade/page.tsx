"use client";
/** Публичная витрина: каталог игр + «создай игру одним промптом». */

import { useEffect, useState } from "react";
import { apiBase } from "@/lib/api";

interface Card {
  slug: string; title: string; tagline: string; description: string;
  emoji: string; author: string; published_at: string;
}

export default function Arcade() {
  const [catalog, setCatalog] = useState<Card[]>([]);
  const [prompt, setPrompt] = useState("");
  const [status, setStatus] = useState<string | null>(null);

  const refresh = () =>
    fetch(apiBase() + "/public/catalog").then((r) => r.json()).then(setCatalog);
  useEffect(() => { refresh(); const t = setInterval(refresh, 15000); return () => clearInterval(t); }, []);

  const create = async () => {
    const token = localStorage.getItem("mf_token") ?? "";
    const r = await fetch(apiBase() + "/public/create", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ prompt, user_token: token || undefined }),
    }).then((x) => x.json());
    if (!r.ok) { setStatus("⚠️ " + r.error); return; }
    localStorage.setItem("mf_token", r.user_token);
    setPrompt("");
    setStatus("🛠 Студия строит твою игру — обычно 5–15 минут. Она сама появится в каталоге.");
    const poll = setInterval(async () => {
      const s = await fetch(apiBase() + `/public/status/${r.project}?user_token=${r.user_token}`)
        .then((x) => x.json());
      if (s.published) { setStatus("✅ Готово! Игра в каталоге ↓"); refresh(); clearInterval(poll); }
      else if (s.state === "failed" || s.state === "crashed") {
        setStatus("✕ Не получилось собрать — попробуй переформулировать."); clearInterval(poll);
      }
    }, 10000);
  };

  return (
    <div style={{ maxWidth: 980, margin: "0 auto", padding: "28px 16px", overflowY: "auto", height: "100vh" }}>
      <h1 style={{ fontSize: 26 }}>🕹 MetaForge Arcade</h1>
      <p style={{ color: "var(--dim)", margin: "6px 0 18px" }}>
        Опиши игру одной фразой — студия ИИ-агентов усилит идею, соберёт её и опубликует здесь.
      </p>

      <div style={{ display: "flex", gap: 8, marginBottom: 8 }}>
        <input className="filter" style={{ fontSize: 15, padding: "10px 12px" }}
               placeholder="например: игра где кот прыгает по крышам и ловит голубей"
               value={prompt} onChange={(e) => setPrompt(e.target.value)}
               onKeyDown={(e) => e.key === "Enter" && create()} />
        <button onClick={create}
                style={{ background: "#152230", border: "1px solid var(--accent)",
                         color: "var(--accent)", borderRadius: 6, padding: "0 18px",
                         font: "inherit", cursor: "pointer" }}>
          ✨ Создать
        </button>
      </div>
      {status && <div style={{ margin: "6px 0 14px", color: "var(--warn)" }}>{status}</div>}

      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(220px, 1fr))",
                    gap: 12, marginTop: 14 }}>
        {catalog.map((c) => (
          <a key={c.slug} href={`/play/${c.slug}`}
             style={{ textDecoration: "none", color: "inherit" }}>
            <div className="panel" style={{ padding: 14, gap: 6, cursor: "pointer" }}>
              <div style={{ fontSize: 40 }}>{c.emoji}</div>
              <b>{c.title}</b>
              <div className="badge">{c.tagline || c.description?.slice(0, 70)}</div>
              <div className="badge">автор: {c.author}</div>
              <div style={{ color: "var(--ok)", marginTop: 4 }}>▶ играть</div>
            </div>
          </a>
        ))}
        {catalog.length === 0 && <div className="badge">каталог пока пуст</div>}
      </div>
    </div>
  );
}
