import React, { useState } from "react";
import { api } from "../api";
import { useAdmin } from "../context";
import { useLoad } from "../hooks";
import { Card, PageHead, Status, StatusBadge, fmtDate } from "../ui.jsx";

const TYPE_LABEL = { critical_incident: "Critical incident", trend_spike: "Trend spike", recurring_complaint: "Recurring complaint" };
const canWork = (admin) => admin && (admin.role === "admin" || admin.role === "handler");

export default function Alerts({ onChanged }) {
  const { admin, notify } = useAdmin();
  const [status, setStatus] = useState("open");
  const [linking, setLinking] = useState({}); // alert id -> issue id picked in its dropdown
  const list = useLoad(() => api.alerts({ status: status === "all" ? "" : status, limit: 200 }), [status]);
  const issues = useLoad(() => api.issues({ open_only: true }), []);
  const allowed = canWork(admin);

  async function act(fn, done) {
    try {
      await fn();
      notify(done);
      list.reload();
      onChanged();
    } catch (e) {
      notify(`⚠ ${e.message}`);
    }
  }

  return (
    <div className="page">
      <PageHead
        title="Alerts"
        deck="Things that need attention, most severe first. Acknowledge an alert once someone is on it, or dismiss it if it is not a real problem."
        right={
          <span className="seg">
            {["open", "acknowledged", "dismissed", "all"].map((k) => (
              <button key={k} className={status === k ? "on" : ""} onClick={() => setStatus(k)}>{k}</button>
            ))}
          </span>
        }
      />
      {!allowed && <p className="notice">Only admins and handlers can acknowledge or dismiss alerts. You are {admin ? `acting as ${admin.full_name} (${admin.role})` : "not signed in (top right)"}.</p>}
      <Card title={list.data ? `${list.data.total} ${status === "all" ? "alerts" : status}` : "Alerts"}>
        <Status loading={list.loading && !list.data} error={list.error} empty={list.data && !list.data.items.length && (status === "open" ? "Nothing needs attention right now." : "No alert here.")} />
        <div className="queue">
          {(list.data?.items || []).map((a) => (
            <div key={a.id} className="item">
              <div>
                <span className={`pill pill-${a.severity}`}>{a.severity}</span>{" "}
                <strong>{a.title}</strong>{" "}
                <span className="muted small">{TYPE_LABEL[a.type] || a.type} · {fmtDate(a.created_at)}</span>
              </div>
              {a.message && <p>{a.message}</p>}
              {a.comment_text && <div className="clamp rtl muted">“{a.comment_text}” <span className="small">(comment #{a.comment_id})</span></div>}
              <div className="meta">
                {a.product && <span className="tag">{a.product}</span>}
                {a.aspect && <span className="tag">{a.aspect}</span>}
                <StatusBadge value={a.status} />
                {a.issue_title && <span className="tag">issue: {a.issue_title}</span>}
                {a.status !== "open" && <span className="muted small">by {a.handled_by_name}, {fmtDate(a.handled_at)}{a.dismiss_reason ? ` — ${a.dismiss_reason}` : ""}</span>}
              </div>
              {a.status === "open" && (
                <div className="row">
                  <select value={linking[a.id] || ""} onChange={(e) => setLinking({ ...linking, [a.id]: e.target.value })} aria-label="Issue to link">
                    <option value="">No issue linked</option>
                    {(issues.data?.items || []).map((i) => <option key={i.id} value={i.id}>#{i.id} {i.title}</option>)}
                  </select>
                  <button className="primary" disabled={!allowed} onClick={() => act(() => api.acknowledgeAlert(a.id, linking[a.id] ? Number(linking[a.id]) : null), "Alert acknowledged")}>Acknowledge</button>
                  <button className="danger" disabled={!allowed}
                    onClick={() => act(() => api.dismissAlert(a.id, window.prompt("Why is this not a real problem? (optional)") || null), "Alert dismissed")}>Dismiss</button>
                </div>
              )}
            </div>
          ))}
        </div>
      </Card>
    </div>
  );
}