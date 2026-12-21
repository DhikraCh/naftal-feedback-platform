import React, { useState } from "react";
import { Bar, BarChart, CartesianGrid, Cell, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api } from "../api";
import Filters from "../components/Filters.jsx";
import Gauge from "../components/Gauge.jsx";
import { useLoad, useReplay } from "../hooks";
import { COLOR, Card, CountUp, Kpi, LABEL, Legend, Reveal, SENTIMENTS, Status } from "../ui.jsx";

const AXIS = { stroke: "var(--rule-strong)", tickLine: false, tick: { fill: "var(--ink-2)", fontSize: 13, fontFamily: "var(--font-text)" } };
const TIP = { background: "var(--bg)", border: "1px solid var(--rule-strong)", borderRadius: 2, fontFamily: "var(--font-text)", color: "var(--ink)" };

// Stacked bars in fixed sentiment order with a thin gap between segments.
function StackedBars({ data, keys, xKey, layout = "horizontal", height = 280 }) {
  const vertical = layout === "vertical";
  return (
    <ResponsiveContainer width="100%" height={height}>
      <BarChart data={data} layout={layout} margin={{ left: vertical ? 30 : 0, right: 8, top: 8 }}>
        <CartesianGrid stroke="var(--rule)" vertical={vertical} horizontal={!vertical} />
        {vertical ? (
          <>
            <XAxis type="number" allowDecimals={false} {...AXIS} />
            <YAxis type="category" dataKey={xKey} width={150} {...AXIS} />
          </>
        ) : (
          <>
            <XAxis dataKey={xKey} {...AXIS} />
            <YAxis allowDecimals={false} {...AXIS} />
          </>
        )}
        <Tooltip cursor={{ fill: "var(--wash)" }} formatter={(v, n) => [v, LABEL[n] || n]} contentStyle={TIP} />
        {keys.map((k, i) => (
          <Bar key={k} dataKey={k} stackId="a" fill={COLOR[k]} stroke="var(--bg)" strokeWidth={1.5} name={k}
            isAnimationActive animationBegin={i * 140} animationDuration={1000} animationEasing="ease-out" />
        ))}
      </BarChart>
    </ResponsiveContainer>
  );
}

const cap = (s) => s.charAt(0).toUpperCase() + s.slice(1);

export default function Dashboard({ meta }) {
  const [f, setF] = useState({});
  const [basis, setBasis] = useState("commented");
  const [gran, setGran] = useState("day");
  const ov = useLoad(() => api.overview(f), [JSON.stringify(f)]);
  const br = useLoad(() => api.breakdown(f), [JSON.stringify(f)]);
  const asp = useLoad(() => api.aspectSentiment(f), [JSON.stringify(f)]);
  const prod = useLoad(() => api.products(f), [JSON.stringify(f)]);
  const tl = useLoad(() => api.timeline({ ...f, basis, granularity: gran }), [JSON.stringify(f), basis, gran]);

  const [heroRef, heroRun, heroInView] = useReplay(0.35);
  const [kpiRef, kpiRun] = useReplay(0.5);

  const o = ov.data;
  const dist = br.data ? SENTIMENTS.map((k) => ({ name: LABEL[k], key: k, count: br.data.overall[k] })) : [];
  const total = o?.total_comments ?? 0;
  const complaints = o ? o.sentiment.neg + o.sentiment.mixed : 0;
  const net = o && total ? (o.sentiment.pos - o.sentiment.neg) / total : 0;
  const topNeg = asp.data?.length ? [...asp.data].sort((a, b) => b.neg - a.neg)[0] : null;
  const deck = o
    ? [
        topNeg && topNeg.neg > 0 ? `${cap(topNeg.aspect)} draws the most criticism, with ${topNeg.neg} negative mentions.` : null,
        o.needs_review ? `${o.needs_review} comments are waiting for a human check.` : "No comments are waiting for a human check.",
      ].filter(Boolean).join(" ")
    : "";

  return (
    <div className="page">
      <section className="hero" ref={heroRef}>
        <div className="hero-copy">
          {o && total > 0 ? (
            <h1 className="hero-title" key={`${complaints}-${total}-${heroRun}`}>
              <span className="line" style={{ "--d": 0 }}><span><CountUp value={complaints} ms={1400} delay={300} /> of {total.toLocaleString("en-US")}</span></span>
              <span className="line" style={{ "--d": 140 }}><span>comments are</span></span>
              <span className="line" style={{ "--d": 280 }}><span>complaints.</span></span>
            </h1>
          ) : (
            <h1 className="hero-title"><span className="line"><span>{ov.loading ? "Reading the forecourt…" : "No comments match."}</span></span></h1>
          )}
          <p className="deck hero-deck">{deck}</p>
        </div>
        <div className="hero-gauge">
          <Gauge net={net} active={heroInView} />
          <p className="gauge-caption">
            <strong>{total ? `${net > 0 ? "+" : net < 0 ? "−" : ""}${Math.abs(Math.round(net * 100))}` : "–"}</strong>
            <span>Net mood: positive minus negative comments, as a share of all comments. E is all negative, F is all positive.</span>
          </p>
        </div>
      </section>


      <Status loading={false} error={ov.error} />
      <div ref={kpiRef}>
        {o && (
        <div className="kpis" key={kpiRun}>
          <Kpi i={0} label="Comments scored" value={o.total_comments} hint={`${o.auto_accepted} accepted automatically`} />
          <Kpi i={1} label="Negative or mixed" value={total ? Math.round((100 * complaints) / total) : 0} suffix="%" hint={`${o.sentiment.neg} negative, ${o.sentiment.mixed} mixed`} />
          <Kpi i={2} label="Need a human check" value={o.needs_review} tone={o.needs_review ? "warn" : ""} hint={`${o.corrected} corrected so far`} />
          <Kpi i={3} label="Average model confidence" value={o.avg_confidence == null ? "–" : Math.round(o.avg_confidence * 100)} suffix={o.avg_confidence == null ? "" : "%"} />
          <Kpi i={4} label="Corrections pending" value={o.pending_corrections} hint="waiting for an admin" />
          <Kpi i={5} label="Ready for retraining" value={`${o.approved_waiting_retraining} / ${o.retrain_threshold}`} hint="approved corrections" />
        </div>
        )}
      </div>

      <Filters value={f} onChange={setF} meta={meta} show={["aspect", "product", "dates"]} />

      <div className="grid2">
        <Card title="How customers feel overall" note="Mixed means a comment praises one aspect and criticises another. It is worked out from the aspects, never stored." right={<Legend />}>
          <Status loading={br.loading && !br.data} error={br.error} />
          {br.data && (
            <Reveal height={260}>
            <ResponsiveContainer width="100%" height={260}>
              <BarChart data={dist} margin={{ top: 22, right: 8 }}>
                <CartesianGrid stroke="var(--rule)" vertical={false} />
                <XAxis dataKey="name" {...AXIS} />
                <YAxis allowDecimals={false} {...AXIS} />
                <Tooltip cursor={{ fill: "var(--wash)" }} contentStyle={TIP} />
                <Bar dataKey="count" name="Comments" radius={[2, 2, 0, 0]} isAnimationActive animationDuration={1100} animationEasing="ease-out" label={{ position: "top", fill: "var(--ink)", fontSize: 15, fontFamily: "var(--font-display)", fontWeight: 600 }}>
                  {dist.map((d) => <Cell key={d.key} fill={COLOR[d.key]} />)}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
            </Reveal>
          )}
        </Card>

        <Card title="What they talk about" note="Each bar counts the aspects mentioned in comments, split by sentiment.">
          <Status loading={asp.loading && !asp.data} error={asp.error} empty={asp.data && !asp.data.length && "No aspects were found in this selection."} />
          {asp.data?.length > 0 && <Reveal height={Math.max(220, asp.data.length * 38 + 40)}><StackedBars data={asp.data} xKey="aspect" keys={["pos", "neu", "neg"]} layout="vertical" height={Math.max(220, asp.data.length * 38 + 40)} /></Reveal>}
        </Card>

        <Card title="Which products" note={prod.data ? `${prod.data.comments_without_product} comments do not name a product.` : ""}>
          <Status loading={prod.loading && !prod.data} error={prod.error} empty={prod.data && !prod.data.items.length && "No products were found in this selection."} />
          {prod.data?.items.length > 0 && <Reveal height={Math.max(220, prod.data.items.length * 44 + 40)}><StackedBars data={prod.data.items} xKey="name" keys={SENTIMENTS} layout="vertical" height={Math.max(220, prod.data.items.length * 44 + 40)} /></Reveal>}
        </Card>

        <Card
          title="Over time"
          right={
            <div className="toggles">
              <span className="seg">
                {[["commented", "Written"], ["ingested", "Imported"]].map(([v, l]) => <button key={v} className={basis === v ? "on" : ""} onClick={() => setBasis(v)}>{l}</button>)}
              </span>
              <span className="seg">
                {["day", "week", "month"].map((g) => <button key={g} className={gran === g ? "on" : ""} onClick={() => setGran(g)}>{g}</button>)}
              </span>
            </div>
          }
        >
          <Status loading={tl.loading && !tl.data} error={tl.error} />
          {tl.data && tl.data.undated_comments > 0 && (
            <p className="notice">{tl.data.undated_comments} comments have no {basis === "commented" ? "written date, because the pipeline output does not carry one," : "date"} so they are not on this chart.{basis === "commented" && " Switch to Imported to see them by import date."}</p>
          )}
          {tl.data && !tl.data.points.length && <p className="deck">Nothing to plot yet.</p>}
          {tl.data?.points.length > 0 && <Reveal height={280}><StackedBars data={tl.data.points} xKey="period" keys={SENTIMENTS} /></Reveal>}
        </Card>
      </div>
    </div>
  );
}