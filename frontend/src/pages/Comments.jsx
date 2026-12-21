import React, { useState } from "react";
import { api } from "../api";
import CommentDetail from "../components/CommentDetail.jsx";
import Filters from "../components/Filters.jsx";
import { useLoad } from "../hooks";
import { PageHead, Pager, SentimentBadge, Status, StatusBadge, fmtDate } from "../ui.jsx";

export default function Comments({ meta }) {
  const [f, setF] = useState({});
  const [sort, setSort] = useState("newest");
  const [page, setPage] = useState(1);
  const [openId, setOpenId] = useState(null);
  const key = JSON.stringify(f);
  const list = useLoad(() => api.comments({ ...f, sort, page, page_size: 25 }), [key, sort, page]);
  const detail = useLoad(() => (openId ? api.comment(openId) : Promise.resolve(null)), [openId]);

  const change = (next) => { setF(next); setPage(1); };
  const d = list.data;

  return (
    <div className="page">
      <PageHead
        title="Every comment"
        deck="All comments the pipeline has scored. Open one to read its aspects and propose a fix."
        right={
          <label className="sortby">Sort by
            <select value={sort} onChange={(e) => { setSort(e.target.value); setPage(1); }}>
              <option value="newest">Newest first</option>
              <option value="oldest">Oldest first</option>
              <option value="confidence_asc">Least confident first</option>
              <option value="confidence_desc">Most confident first</option>
            </select>
          </label>
        }
      />
      <Filters value={f} onChange={change} meta={meta} show={["q", "sentiment", "aspect", "product", "status", "dates"]} />
      <div className="card">
        <Status loading={list.loading && !d} error={list.error} empty={d && !d.items.length && "No comments match these filters. Reset the filters to see everything."} />
        {d?.items.length > 0 && (
          <>
            <table>
              <thead><tr><th>Comment</th><th>Overall</th><th>Aspects</th><th>Products</th><th>Status</th><th>Date</th></tr></thead>
              <tbody>
                {d.items.map((c) => (
                  <tr key={c.id} className="click" onClick={() => setOpenId(c.id)}>
                    <td className="text-cell"><div className="clamp rtl">{c.text}</div></td>
                    <td><SentimentBadge value={c.overall_sentiment} /></td>
                    <td><div className="tags">{c.aspects.map((a, i) => <span key={i} className="tag">{a.aspect} <span className={`badge-${a.sentiment}`}>{{ pos: "▲", neu: "●", neg: "▼" }[a.sentiment]}</span></span>)}</div></td>
                    <td><div className="tags">{c.products.map((p) => <span key={p} className="tag">{p}</span>)}</div></td>
                    <td><StatusBadge value={c.review_status} /></td>
                    <td className="muted small">{fmtDate(c.commented_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <Pager page={d.page} pages={d.pages} total={d.total} onPage={setPage} />
          </>
        )}
      </div>

      {openId && (
        <>
          <div className="drawer-back" onClick={() => setOpenId(null)} />
          <aside className="drawer">
            <div className="page-head"><h2>Comment #{openId}</h2><button onClick={() => setOpenId(null)}>Close ✕</button></div>
            <Status loading={detail.loading && !detail.data} error={detail.error} />
            {detail.data && <CommentDetail comment={detail.data} meta={meta} editable onChanged={() => { detail.reload(); list.reload(); }} />}
          </aside>
        </>
      )}
    </div>
  );
}