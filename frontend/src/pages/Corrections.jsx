import React, { useState } from "react";
import { api } from "../api";
import { useAdmin } from "../context";
import { useLoad } from "../hooks";
import { Card, PageHead, Status, StatusBadge, describeCorrection, fmtDate } from "../ui.jsx";

export default function Corrections({ onChanged }) {
  const { admin, notify } = useAdmin();
  const [status, setStatus] = useState("pending");
  const list = useLoad(() => api.corrections({ status, limit: 200 }), [status]);
  const isAdmin = admin?.role === "admin";

  async function decide(c, approve) {
    try {
      if (approve) await api.approve(c.id);
      else await api.reject(c.id, window.prompt("Reason for rejecting (optional)") || null);
      notify(approve ? "Approved: the segment was updated" : "Rejected");
      list.reload();
      onChanged();
    } catch (e) {
      notify(`⚠ ${e.message}`);
    }
  }

  return (
    <div className="page">
      <PageHead
        title="Proposed fixes"
        deck="Reviewers propose changes here. Nothing in the data changes until an admin approves."
        right={<span className="seg">{["pending", "approved", "rejected"].map((s) => <button key={s} className={status === s ? "on" : ""} onClick={() => setStatus(s)}>{s}</button>)}</span>}
      />
      {!isAdmin && status === "pending" && <p className="notice">Only users with the admin role can approve or reject. You are {admin ? `acting as ${admin.full_name} (${admin.role})` : "not signed in (top right)"}.</p>}
      <Card title={list.data ? `${list.data.total} ${status}` : status}>
        <Status loading={list.loading && !list.data} error={list.error} empty={list.data && !list.data.items.length && `No ${status} corrections.`} />
        {list.data?.items.length > 0 && (
          <table>
            <thead><tr><th>Text</th><th>Change</th><th>By</th><th>Status</th><th /></tr></thead>
            <tbody>
              {list.data.items.map((c) => (
                <tr key={c.id}>
                  <td className="text-cell"><div className="clamp rtl">“{c.segment_text ?? c.comment_text}”</div><div className="muted small">comment #{c.comment_id}{c.segment_id === null && " · whole comment"}</div></td>
                  <td>{describeCorrection(c)}{c.reason && <div className="muted small">{c.reason}</div>}{c.reject_reason && <div className="muted small">rejected: {c.reject_reason}</div>}</td>
                  <td className="small">{c.proposed_by_name}<div className="muted">{fmtDate(c.proposed_at)}</div></td>
                  <td><StatusBadge value={c.status} /></td>
                  <td>{c.status === "pending" && isAdmin && <><button className="primary" onClick={() => decide(c, true)}>Approve</button> <button className="danger" onClick={() => decide(c, false)}>Reject</button></>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
    </div>
  );
}