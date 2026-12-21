import React, { useState } from "react";
import { api } from "../api";
import { useAdmin } from "../context";
import { SentimentBadge, StatusBadge, describeCorrection, fmtDate } from "../ui.jsx";

// The proposed fixes of one segment (or of the whole comment), with Approve / Reject for admins.
function CorrectionHistory({ items, onChanged }) {
  const { admin, notify } = useAdmin();
  if (!items.length) return null;

  async function decide(c, approve) {
    try {
      if (approve) await api.approve(c.id);
      else await api.reject(c.id, window.prompt("Reason for rejecting (optional)") || null);
      notify(approve ? "Approved: data updated" : "Rejected");
      onChanged();
    } catch (e) {
      notify(`⚠ ${e.message}`);
    }
  }

  return (
    <>
      <ul className="hist">
        {items.map((c) => (
          <li key={c.id}>
            {describeCorrection(c)} <StatusBadge value={c.status} /> by {c.proposed_by_name}
            {c.reason ? ` ("${c.reason}")` : ""}
            {c.status === "pending" && admin?.role === "admin" && (
              <> <button onClick={() => decide(c, true)}>Approve</button> <button className="danger" onClick={() => decide(c, false)}>Reject</button></>
            )}
          </li>
        ))}
      </ul>
      {items.some((c) => c.status === "pending") && admin?.role !== "admin" && <div className="muted small">Waiting for an admin to approve.</div>}
    </>
  );
}

function SegmentEditor({ seg, meta, editable, onChanged }) {
  const { admin, notify } = useAdmin();
  const [sentiment, setSentiment] = useState(seg.sentiment);
  const [aspect, setAspect] = useState(seg.aspect);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const changed = sentiment !== seg.sentiment || aspect !== seg.aspect;

  async function submit() {
    setBusy(true);
    try {
      if (sentiment !== seg.sentiment) await api.propose({ segment_id: seg.id, field: "sentiment", new_value: sentiment, reason: reason || null });
      if (aspect !== seg.aspect) await api.propose({ segment_id: seg.id, field: "aspect", new_value: aspect, reason: reason || null });
      notify("Correction proposed");
      setReason("");
      onChanged();
    } catch (e) {
      notify(`⚠ ${e.message}`);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="segment">
      <div>
        <strong>{seg.aspect}</strong> <SentimentBadge value={seg.sentiment} />{" "}
        <span className="muted small">confidence {(seg.confidence * 100).toFixed(0)}%</span>
      </div>
      <div className="rtl muted">“{seg.text}”</div>

      {editable && (
        <div className="row">
          <select value={sentiment} onChange={(e) => setSentiment(e.target.value)} aria-label="Sentiment">
            {meta.sentiments.map((s) => <option key={s} value={s}>{s}</option>)}
          </select>
          <select value={aspect} onChange={(e) => setAspect(e.target.value)} aria-label="Aspect">
            {meta.aspects.map((a) => <option key={a.id} value={a.name}>{a.name}</option>)}
          </select>
          <input placeholder="Reason (optional)" value={reason} onChange={(e) => setReason(e.target.value)} />
          <button className="primary" disabled={!changed || busy || !admin} onClick={submit}
            title={!admin ? "Choose who you are (top right) first" : ""}>
            Propose fix
          </button>
        </div>
      )}
      <CorrectionHistory items={seg.corrections} onChanged={onChanged} />
    </div>
  );
}

// Fixes that belong to the whole comment: its sentiment (when the model found no aspect) and aspects the model missed.
function CommentLevelEditor({ comment, meta, onChanged }) {
  const { admin, notify } = useAdmin();
  const noSegments = comment.segments.length === 0;
  const taken = new Set(comment.segments.map((g) => g.aspect));
  const free = meta.aspects.filter((a) => !taken.has(a.name));
  const current = comment.overall_sentiment;
  const [sentiment, setSentiment] = useState(current === "mixed" ? "neu" : current);
  const [aspect, setAspect] = useState("");
  const [aspectSentiment, setAspectSentiment] = useState("neg");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);

  async function send(body, done) {
    setBusy(true);
    try {
      await api.propose({ comment_id: comment.id, reason: reason || null, ...body });
      notify(done);
      setReason("");
      setAspect("");
      onChanged();
    } catch (e) {
      notify(`⚠ ${e.message}`);
    } finally {
      setBusy(false);
    }
  }
  const title = !admin ? "Choose who you are (top right) first" : "";

  return (
    <div className="segment">
      <strong>Whole comment</strong>
      {noSegments && (
        <p className="muted small">The model found no aspect in this comment, so its sentiment is the whole-comment answer. Fix it here, or add the aspect it missed below.</p>
      )}
      {noSegments && (
        <div className="row">
          <select value={sentiment} onChange={(e) => setSentiment(e.target.value)} aria-label="Comment sentiment">
            {meta.sentiments.map((s) => <option key={s} value={s}>{s}</option>)}
          </select>
          <button disabled={busy || !admin || sentiment === current} title={title}
            onClick={() => send({ field: "comment_sentiment", new_value: sentiment }, "Sentiment fix proposed")}>
            Propose sentiment
          </button>
        </div>
      )}
      <div className="row">
        <select value={aspect} onChange={(e) => setAspect(e.target.value)} aria-label="Missed aspect">
          <option value="">Add an aspect the model missed…</option>
          {free.map((a) => <option key={a.id} value={a.name}>{a.name}</option>)}
        </select>
        <select value={aspectSentiment} onChange={(e) => setAspectSentiment(e.target.value)} aria-label="Sentiment of the added aspect">
          {meta.sentiments.map((s) => <option key={s} value={s}>{s}</option>)}
        </select>
        <input placeholder="Reason (optional)" value={reason} onChange={(e) => setReason(e.target.value)} />
        <button className="primary" disabled={busy || !admin || !aspect} title={title}
          onClick={() => send({ field: "add_aspect", new_value: aspect, new_sentiment: aspectSentiment }, "Aspect proposed")}>
          Propose aspect
        </button>
      </div>
      <CorrectionHistory items={comment.comment_corrections} onChanged={onChanged} />
    </div>
  );
}

export default function CommentDetail({ comment, meta, editable = false, onChanged = () => {} }) {
  const { admin, notify } = useAdmin();
  const [busy, setBusy] = useState(false);
  const hasPending = [...comment.comment_corrections, ...comment.segments.flatMap((g) => g.corrections)].some((c) => c.status === "pending");
  const canConfirm = editable && comment.review_status === "needs_review";

  async function confirm() {
    setBusy(true);
    try {
      await api.confirm(comment.id);
      notify("Confirmed: the model was right");
      onChanged();
    } catch (e) {
      notify(`⚠ ${e.message}`);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div>
      <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
        <SentimentBadge value={comment.overall_sentiment} />
        <StatusBadge value={comment.review_status} />
        <span className="muted small">#{comment.id} · model: {comment.model_sentiment} ({(comment.model_confidence * 100).toFixed(0)}%) · {fmtDate(comment.commented_at || comment.ingested_at)}{comment.commented_at ? "" : " (imported)"}</span>
      </div>
      <div className="detail-text rtl">{comment.text}</div>
      <div className="tags" style={{ marginBottom: 12 }}>
        {comment.products.map((p) => <span key={p} className="tag">📦 {p}</span>)}
        {comment.review_reasons.map((r) => <span key={r} className="tag">⚑ {r}</span>)}
      </div>

      {comment.confirmed_by_name && (
        <p className="muted small">✓ Confirmed as correct by {comment.confirmed_by_name}, {fmtDate(comment.confirmed_at)}.</p>
      )}
      {canConfirm && (
        <div className="row" style={{ marginBottom: 12 }}>
          <button className="primary" disabled={busy || !admin || hasPending} onClick={confirm}
            title={!admin ? "Choose who you are (top right) first" : hasPending ? "Approve or reject the pending fix first" : ""}>
            ✓ The model was right
          </button>
          <span className="muted small">Nothing to change here: take it out of the queue.</span>
        </div>
      )}

      {comment.segments.map((seg) => (
        <SegmentEditor key={`${seg.id}-${seg.sentiment}-${seg.aspect}`} seg={seg} meta={meta} editable={editable} onChanged={onChanged} />
      ))}
      {editable ? (
        <CommentLevelEditor key={`${comment.id}-${comment.segments.length}-${comment.overall_sentiment}`} comment={comment} meta={meta} onChanged={onChanged} />
      ) : (
        comment.segments.length === 0 && <div className="notice">No aspect was found in this comment: its sentiment is the model's whole-comment answer.</div>
      )}
    </div>
  );
}