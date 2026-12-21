import React, { useEffect, useState } from "react";
import { api } from "../api";
import { useAdmin } from "../context";
import { useLoad } from "../hooks";
import { Card, PageHead, SentimentBadge, Status, StatusBadge, fmtDate } from "../ui.jsx";

const NEXT_LABEL = {
  under_investigation: "Start investigating",
  action_taken: "Mark action taken",
  resolved: "Close issue",
};
const canWork = (admin) => admin && (admin.role === "admin" || admin.role === "handler");

// New issue: pick the product + aspect, tick the complaints that belong together, optionally assign an owner.
function NewIssue({ meta, onCreated, onCancel }) {
  const { admin, admins, notify } = useAdmin();
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [productId, setProductId] = useState("");
  const [aspectId, setAspectId] = useState("");
  const [owner, setOwner] = useState("");
  const [picked, setPicked] = useState(new Set());
  const [busy, setBusy] = useState(false);
  const ready = productId && aspectId;
  const candidates = useLoad(
    () => (ready ? api.issueCandidates({ product_id: productId, aspect_id: aspectId }) : Promise.resolve([])),
    [productId, aspectId]
  );
  const owners = admins.filter((a) => a.role === "admin" || a.role === "handler");

  useEffect(() => { setPicked(new Set()); }, [productId, aspectId]);
  const toggle = (id) => setPicked((p) => { const n = new Set(p); n.has(id) ? n.delete(id) : n.add(id); return n; });

  async function create() {
    setBusy(true);
    try {
      const issue = await api.createIssue({
        title, description: description || null, product_id: Number(productId), aspect_id: Number(aspectId),
        assigned_to: owner ? Number(owner) : null, comment_ids: [...picked],
      });
      notify("Issue created");
      onCreated(issue.id);
    } catch (e) {
      notify(`⚠ ${e.message}`);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card title="New issue" note="Choose what the problem is about, then tick the complaints that belong to it.">
      <div className="filters">
        <label className="grow">Title<input value={title} onChange={(e) => setTitle(e.target.value)} placeholder="e.g. B13 cylinders missing in Blida" /></label>
        <label>Product
          <select value={productId} onChange={(e) => setProductId(e.target.value)}>
            <option value="">Choose…</option>
            {meta.products.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
          </select>
        </label>
        <label>Aspect
          <select value={aspectId} onChange={(e) => setAspectId(e.target.value)}>
            <option value="">Choose…</option>
            {meta.aspects.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
          </select>
        </label>
        <label>Owner
          <select value={owner} onChange={(e) => setOwner(e.target.value)}>
            <option value="">Nobody yet</option>
            {owners.map((a) => <option key={a.id} value={a.id}>{a.full_name}</option>)}
          </select>
        </label>
      </div>
      <label className="grow">Description (optional)
        <textarea value={description} onChange={(e) => setDescription(e.target.value)} rows={2} style={{ width: "100%" }} />
      </label>

      {ready && (
        <>
          <h3>Negative comments about this product and aspect</h3>
          <Status loading={candidates.loading} error={candidates.error} empty={candidates.data && !candidates.data.length && "No negative comment matches. You can still create the issue and add comments later."} />
          <div className="queue">
            {(candidates.data || []).map((c) => (
              <label key={c.id} className={`item ${picked.has(c.id) ? "sel" : ""}`}>
                <input type="checkbox" checked={picked.has(c.id)} onChange={() => toggle(c.id)} />{" "}
                <span className="clamp rtl">{c.text}</span>
                <span className="muted small"> #{c.id} · {fmtDate(c.commented_at || c.ingested_at)}</span>
              </label>
            ))}
          </div>
        </>
      )}
      <div className="row">
        <button className="primary" disabled={busy || !canWork(admin) || !title.trim() || !ready} onClick={create}
          title={!canWork(admin) ? "Only admins and handlers can open issues. Choose who you are (top right)." : ""}>
          Create issue{picked.size ? ` with ${picked.size} comment${picked.size > 1 ? "s" : ""}` : ""}
        </button>
        <button onClick={onCancel}>Cancel</button>
      </div>
    </Card>
  );
}

function IssueDetail({ id, meta, onChanged }) {
  const { admin, admins, notify } = useAdmin();
  const detail = useLoad(() => api.issue(id), [id]);
  const [note, setNote] = useState("");
  const [adding, setAdding] = useState(false);
  const issue = detail.data;
  const candidates = useLoad(
    () => (adding && issue ? api.issueCandidates({ product_id: issue.product_id, aspect_id: issue.aspect_id, issue_id: issue.id }) : Promise.resolve([])),
    [adding, issue?.id, issue?.comment_count]
  );
  const owners = admins.filter((a) => a.role === "admin" || a.role === "handler");
  const allowed = canWork(admin);

  async function act(fn, done) {
    try {
      await fn();
      if (done) notify(done);
      detail.reload();
      onChanged();
    } catch (e) {
      notify(`⚠ ${e.message}`);
    }
  }

  if (detail.loading && !issue) return <Status loading />;
  if (detail.error) return <Status error={detail.error} />;
  if (!issue) return null;

  return (
    <div>
      <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
        <StatusBadge value={issue.status} />
        <span className="muted small">#{issue.id} · {issue.product} · {issue.aspect} · opened by {issue.created_by_name}, {fmtDate(issue.created_at)}</span>
      </div>
      <h3>{issue.title}</h3>
      {issue.description && <p>{issue.description}</p>}

      <div className="row">
        <label>Owner
          <select value={issue.assigned_to || ""} disabled={!allowed}
            onChange={(e) => act(() => api.editIssue(issue.id, { assigned_to: e.target.value ? Number(e.target.value) : null }), "Owner updated")}>
            <option value="">Nobody</option>
            {owners.map((a) => <option key={a.id} value={a.id}>{a.full_name}</option>)}
          </select>
        </label>
        {issue.allowed_next.length > 0 && (
          <>
            <input placeholder="Note (optional)" value={note} onChange={(e) => setNote(e.target.value)} />
            {issue.allowed_next.map((to) => (
              <button key={to} className={to === "resolved" ? "primary" : ""} disabled={!allowed}
                title={!allowed ? "Only admins and handlers can change an issue" : ""}
                onClick={() => act(() => api.setIssueStatus(issue.id, to, note).then(() => setNote("")), `Issue is now ${to.replace("_", " ")}`)}>
                {to === "under_investigation" && issue.status !== "new" ? "Back to investigation" : NEXT_LABEL[to] || to}
              </button>
            ))}
          </>
        )}
      </div>

      <h3>Complaints in this issue ({issue.comments.length})</h3>
      {issue.comments.length === 0 && <p className="muted">No complaint is linked yet.</p>}
      <div className="queue">
        {issue.comments.map((c) => (
          <div key={c.id} className="item">
            <div className="clamp rtl">{c.text}</div>
            <div className="meta">
              <SentimentBadge value={c.overall_sentiment} />
              <span className="muted small">#{c.id} · {fmtDate(c.commented_at || c.ingested_at)}</span>
              {allowed && <button className="danger" onClick={() => act(() => api.removeIssueComment(issue.id, c.id), "Removed from the issue")}>Remove</button>}
            </div>
          </div>
        ))}
      </div>
      {allowed && <button onClick={() => setAdding(!adding)}>{adding ? "Hide" : "Add more complaints"}</button>}
      {adding && (
        <div className="queue">
          <Status loading={candidates.loading} error={candidates.error} empty={candidates.data && !candidates.data.length && "No other negative comment matches this product and aspect."} />
          {(candidates.data || []).map((c) => (
            <div key={c.id} className="item">
              <div className="clamp rtl">{c.text}</div>
              <div className="meta">
                <span className="muted small">#{c.id} · {fmtDate(c.commented_at || c.ingested_at)}</span>
                <button onClick={() => act(() => api.addIssueComments(issue.id, [c.id]), "Added to the issue")}>Add</button>
              </div>
            </div>
          ))}
        </div>
      )}

      <h3>History</h3>
      <ul className="hist">
        {issue.history.map((h, i) => (
          <li key={i}>
            {h.from_status ? <>{h.from_status.replace("_", " ")} → <strong>{h.to_status.replace("_", " ")}</strong></> : <strong>opened</strong>}
            {" "}by {h.changed_by_name} · {fmtDate(h.changed_at)}{h.note ? ` — ${h.note}` : ""}
          </li>
        ))}
      </ul>
    </div>
  );
}

export default function Issues({ meta, onChanged }) {
  const [filter, setFilter] = useState("open");
  const [selected, setSelected] = useState(null);
  const [creating, setCreating] = useState(false);
  const { admin } = useAdmin();
  const params = filter === "open" ? { open_only: true } : filter === "all" ? {} : { status: filter };
  const list = useLoad(() => api.issues(params), [filter]);
  const items = list.data?.items || [];
  const refresh = () => { list.reload(); onChanged(); };

  useEffect(() => {
    if (!selected && !creating && items.length) setSelected(items[0].id);
  }, [items, selected, creating]);

  return (
    <div className="page">
      <PageHead
        title="Issues"
        deck="Group related complaints into one problem, give it an owner, and follow it until it is closed."
        right={
          <span className="seg">
            {[["open", "Open"], ["resolved", "Resolved"], ["all", "All"]].map(([k, label]) => (
              <button key={k} className={filter === k ? "on" : ""} onClick={() => { setFilter(k); setSelected(null); }}>{label}</button>
            ))}
          </span>
        }
      />
      {!canWork(admin) && <p className="notice">Only admins and handlers can open or change issues. You are {admin ? `acting as ${admin.full_name} (${admin.role})` : "not signed in (top right)"}.</p>}
      {creating ? (
        <NewIssue meta={meta} onCancel={() => setCreating(false)}
          onCreated={(id) => { setCreating(false); setFilter("open"); setSelected(id); refresh(); }} />
      ) : (
        <div className="split">
          <Card title={list.data ? `${list.data.total} issue${list.data.total === 1 ? "" : "s"}` : "Issues"}
            right={<button className="primary" disabled={!canWork(admin)} onClick={() => setCreating(true)}>New issue</button>}>
            <Status loading={list.loading && !list.data} error={list.error} empty={list.data && !items.length && "No issue here yet."} />
            <div className="queue">
              {items.map((i) => (
                <div key={i.id} className={`item ${selected === i.id ? "sel" : ""}`} onClick={() => setSelected(i.id)}>
                  <div>{i.title}</div>
                  <div className="meta">
                    <StatusBadge value={i.status} />
                    <span className="tag">{i.product}</span><span className="tag">{i.aspect}</span>
                    <span className="muted small">{i.comment_count} comment{i.comment_count === 1 ? "" : "s"} · {i.assigned_to_name || "unassigned"}</span>
                  </div>
                </div>
              ))}
            </div>
          </Card>
          <Card title={selected ? `Issue #${selected}` : "Select an issue"}>
            {selected && <IssueDetail key={selected} id={selected} meta={meta} onChanged={refresh} />}
          </Card>
        </div>
      )}
    </div>
  );
}