import React, { useEffect, useState } from "react";
import { api } from "../api";
import CommentDetail from "../components/CommentDetail.jsx";
import { useAdmin } from "../context";
import { useLoad } from "../hooks";
import { Card, PageHead, SentimentBadge, Status, pct } from "../ui.jsx";

// Admin tool: pull random auto-accepted comments into the queue, to measure how often the model is really right.
function AuditCheck({ summary, onChanged }) {
  const { admin, notify } = useAdmin();
  const [n, setN] = useState(100);
  const [busy, setBusy] = useState(false);
  const s = summary.data;

  async function pull() {
    setBusy(true);
    try {
      const r = await api.auditSample(Number(n));
      notify(r.pulled_in ? `${r.pulled_in} random comments added to the queue` : "No auto-accepted comments left to sample");
      onChanged();
    } catch (e) {
      notify(`⚠ ${e.message}`);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card title="Accuracy check" note="Random comments the model was sure about, sent to a human. The share a reviewer confirms is the model's real hit rate on confident answers.">
      {s && s.sampled > 0 && (
        <p>
          {s.sampled} sampled · {s.waiting} waiting · {s.confirmed} confirmed · {s.corrected} corrected
          {s.agreement !== null && <> · <strong>{pct(s.confirmed, s.confirmed + s.corrected)} agreement</strong></>}
        </p>
      )}
      {admin?.role === "admin" ? (
        <div className="row">
          <input type="number" min="1" max="500" value={n} onChange={(e) => setN(e.target.value)} aria-label="How many comments" style={{ width: 90 }} />
          <button disabled={busy} onClick={pull}>Pull random comments into the queue</button>
        </div>
      ) : (
        <p className="muted small">Only an admin can start an accuracy check.</p>
      )}
    </Card>
  );
}

export default function Review({ meta, onChanged }) {
  const [reason, setReason] = useState("");
  const [page, setPage] = useState(1);
  const [selected, setSelected] = useState(null);
  const queue = useLoad(
    () => api.comments({ needs_review: true, sort: "confidence_asc", page, page_size: 50 }),
    [page]
  );
  const items = queue.data?.items || [];
  const shown = reason ? items.filter((c) => c.review_reasons.includes(reason)) : items;

  useEffect(() => {
    if (!selected && shown.length) setSelected(shown[0].id);
  }, [shown, selected]);

  const detail = useLoad(() => (selected ? api.comment(selected) : Promise.resolve(null)), [selected]);
  const audit = useLoad(() => api.auditSummary(), []);
  const refresh = () => { detail.reload(); queue.reload(); audit.reload(); onChanged(); };

  return (
    <div className="page">
      <PageHead
        title="Needs a human check"
        deck="The model was unsure about these. Read each one: confirm the model was right, or propose a fix."
        right={
          <label className="sortby">Reason flagged
            <select value={reason} onChange={(e) => { setReason(e.target.value); setSelected(null); }}>
              <option value="">Any reason</option>
              {meta.review_reasons.map((r) => <option key={r.id} value={r.name}>{r.name}</option>)}
            </select>
          </label>
        }
      />
      <AuditCheck summary={audit} onChanged={refresh} />
      <div className="split">
        <Card title={queue.data ? `${queue.data.total} waiting` : "Queue"} note="Least confident first. A comment leaves this list when a reviewer confirms it, or when an admin approves a fix for it.">
          <Status loading={queue.loading && !queue.data} error={queue.error} empty={queue.data && !shown.length && "Nothing is waiting for review."} />
          <div className="queue">
            {shown.map((c) => (
              <div key={c.id} className={`item ${selected === c.id ? "sel" : ""}`} onClick={() => setSelected(c.id)}>
                <div className="clamp rtl">{c.text}</div>
                <div className="meta">
                  <SentimentBadge value={c.overall_sentiment} />
                  <span className="muted small">{Math.round(c.model_confidence * 100)}%</span>
                  {c.review_reasons.map((r) => <span key={r} className="tag">{r}</span>)}
                  {c.aspects.length === 0 && <span className="tag">no aspects</span>}
                </div>
              </div>
            ))}
          </div>
          {queue.data && queue.data.pages > 1 && (
            <div className="pager"><button disabled={page <= 1} onClick={() => setPage(page - 1)}>←</button> {page}/{queue.data.pages} <button disabled={page >= queue.data.pages} onClick={() => setPage(page + 1)}>→</button></div>
          )}
        </Card>
        <Card title={selected ? `Comment #${selected}` : "Select a comment"}>
          <Status loading={detail.loading && !detail.data} error={detail.error} />
          {detail.data && <CommentDetail comment={detail.data} meta={meta} editable onChanged={refresh} />}
        </Card>
      </div>
    </div>
  );
}