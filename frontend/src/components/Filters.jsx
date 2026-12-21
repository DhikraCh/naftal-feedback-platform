import React from "react";
import { LABEL, SENTIMENTS } from "../ui.jsx";

// Controlled filter bar. `value` is a plain object, `onChange` gets the new object.
export default function Filters({ value, onChange, meta, show = ["sentiment", "aspect", "product", "dates"] }) {
  const set = (k) => (e) => onChange({ ...value, [k]: e.target.value });
  return (
    <div className="filters">
      {show.includes("q") && (
        <label className="grow">Search text<input value={value.q || ""} onChange={set("q")} placeholder="word in the comment…" /></label>
      )}
      {show.includes("sentiment") && (
        <label>Sentiment
          <select value={value.sentiment || ""} onChange={set("sentiment")}>
            <option value="">All</option>
            {SENTIMENTS.map((s) => <option key={s} value={s}>{LABEL[s]}</option>)}
          </select>
        </label>
      )}
      {show.includes("aspect") && (
        <label>Aspect
          <select value={value.aspect || ""} onChange={set("aspect")}>
            <option value="">All</option>
            {meta.aspects.map((a) => <option key={a.id} value={a.name}>{a.name}</option>)}
          </select>
        </label>
      )}
      {show.includes("product") && (
        <label>Product
          <select value={value.product || ""} onChange={set("product")}>
            <option value="">All</option>
            {meta.products.map((p) => <option key={p.id} value={p.name}>{p.name}</option>)}
          </select>
        </label>
      )}
      {show.includes("status") && (
        <label>Review status
          <select value={value.review_status || ""} onChange={set("review_status")}>
            <option value="">All</option>
            <option value="needs_review">Needs review</option>
            <option value="auto_accepted">Auto accepted</option>
            <option value="corrected">Corrected</option>
          </select>
        </label>
      )}
      {show.includes("dates") && (
        <>
          <label>From<input type="date" value={value.date_from || ""} onChange={set("date_from")} /></label>
          <label>To<input type="date" value={value.date_to || ""} onChange={set("date_to")} /></label>
        </>
      )}
      <button onClick={() => onChange({})}>Reset</button>
    </div>
  );
}