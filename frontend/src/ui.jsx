import React, { useEffect, useState } from "react";
import { useReplay } from "./hooks";

export const SENTIMENTS = ["pos", "neu", "neg", "mixed"];
export const LABEL = { pos: "Positive", neu: "Neutral", neg: "Negative", mixed: "Mixed" };
// Each sentiment also has a glyph, so meaning never depends on colour alone.
export const GLYPH = { pos: "▲", neu: "●", neg: "▼", mixed: "◆" };
export const COLOR = {
  pos: "var(--s-pos)", neu: "var(--s-neu)", neg: "var(--s-neg)", mixed: "var(--s-mixed)",
};

export function SentimentBadge({ value }) {
  return (
    <span className={`badge badge-${value}`}>
      <span aria-hidden="true">{GLYPH[value]}</span> {LABEL[value] || value}
    </span>
  );
}

export function StatusBadge({ value }) {
  const text = { auto_accepted: "Auto accepted", needs_review: "Needs review", confirmed: "Confirmed", corrected: "Corrected",
    pending: "Pending", approved: "Approved", rejected: "Rejected",
    open: "Open", acknowledged: "Acknowledged", dismissed: "Dismissed",
    new: "New", under_investigation: "Under investigation", action_taken: "Action taken", resolved: "Resolved",
    low: "Low", medium: "Medium", high: "High", critical: "Critical" }[value] || value;
  return <span className={`pill pill-${value}`}>{text}</span>;
}

export function Legend() {
  return (
    <div className="legend">
      {SENTIMENTS.map((s) => (
        <span key={s}><i style={{ background: COLOR[s] }} /> {LABEL[s]}</span>
      ))}
    </div>
  );
}

const reduced = () => typeof window !== "undefined" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

// Counts up from 0 when the number first appears or changes. Plain number if motion is reduced.
export function CountUp({ value, ms = 1100, delay = 0 }) {
  const [shown, setShown] = useState(reduced() ? value : 0);
  useEffect(() => {
    if (reduced()) { setShown(value); return; }
    let raf, start;
    const from = 0;
    const tick = (now) => {
      start ??= now;
      const k = Math.min(1, (now - start) / ms);
      setShown(Math.round(from + (value - from) * (1 - Math.pow(1 - k, 3))));
      if (k < 1) raf = requestAnimationFrame(tick);
    };
    const t = setTimeout(() => { raf = requestAnimationFrame(tick); }, delay);
    return () => { clearTimeout(t); cancelAnimationFrame(raf); };
  }, [value, ms, delay]);
  return <>{shown.toLocaleString("en-US")}</>;
}

// One figure of the ledger row. A number counts up; a string is shown as is.
export function Kpi({ label, value, suffix = "", hint, tone, i = 0 }) {
  return (
    <div className={`kpi ${tone ? `kpi-${tone}` : ""}`} style={{ "--i": i }}>
      <div className="kpi-value">
        {typeof value === "number" ? <CountUp value={value} delay={500 + i * 70} /> : value}
        {suffix && <span className="kpi-suffix">{suffix}</span>}
      </div>
      <div className="kpi-label">{label}</div>
      {hint && <div className="kpi-hint">{hint}</div>}
    </div>
  );
}

// Draws its chart only once it scrolls into view, and redraws it (bars grow from zero) every time it returns.
export function Reveal({ height, children }) {
  const [ref, run, inView, seen] = useReplay(0.2);
  return (
    <div ref={ref} style={{ minHeight: height }}>
      {seen && inView ? <React.Fragment key={run}>{children}</React.Fragment> : null}
    </div>
  );
}

export function PageHead({ title, deck, right }) {
  return (
    <header className="page-head">
      <div>
        <h1>{title}</h1>
        {deck && <p className="deck">{deck}</p>}
      </div>
      {right}
    </header>
  );
}

export function Card({ title, note, children, right }) {
  return (
    <section className="card">
      <header className="card-head">
        <h2>{title}</h2>
        {right}
      </header>
      {note && <p className="muted small">{note}</p>}
      {children}
    </section>
  );
}

export function Pager({ page, pages, total, onPage }) {
  return (
    <div className="pager">
      <span className="muted">{total} comments</span>
      <button disabled={page <= 1} onClick={() => onPage(page - 1)}>← Prev</button>
      <span>Page {page} / {pages}</span>
      <button disabled={page >= pages} onClick={() => onPage(page + 1)}>Next →</button>
    </div>
  );
}

export const Status = ({ loading, error, empty }) => {
  if (loading) return <p className="muted">Loading…</p>;
  if (error) return <p className="error">⚠ {error}</p>;
  if (empty) return <p className="muted">{empty}</p>;
  return null;
};

export const fmtDate = (iso) => (iso ? new Date(iso).toLocaleString([], { dateStyle: "medium", timeStyle: "short" }) : "—");
export const pct = (n, d) => (d ? `${Math.round((100 * n) / d)}%` : "—");

// What a correction does, in words. Segment fixes change one field; whole-comment fixes add an aspect or set the sentiment.
export const describeCorrection = (c) =>
  c.field === "add_aspect" ? (
    <>add aspect <strong>{c.new_value}</strong> ({c.new_sentiment})</>
  ) : c.field === "comment_sentiment" ? (
    <>comment sentiment: {c.old_value} → <strong>{c.new_value}</strong></>
  ) : (
    <>{c.field}: {c.old_value} → <strong>{c.new_value}</strong></>
  );