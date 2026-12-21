// One place that talks to FastAPI. Every call returns parsed JSON or throws Error(detail).
const ADMIN_KEY = "naftal.adminId";

export const getAdminId = () => {
  try { return localStorage.getItem(ADMIN_KEY) || ""; } catch { return ""; }
};
export const setAdminId = (id) => {
  try { id ? localStorage.setItem(ADMIN_KEY, id) : localStorage.removeItem(ADMIN_KEY); } catch { /* private mode */ }
};

export const qs = (params = {}) => {
  const u = new URLSearchParams();
  Object.entries(params).forEach(([k, v]) => {
    if (v !== "" && v !== null && v !== undefined) u.set(k, v);
  });
  const s = u.toString();
  return s ? `?${s}` : "";
};

async function request(path, { method = "GET", body } = {}) {
  const headers = {};
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const admin = getAdminId();
  if (admin) headers["X-Admin-Id"] = admin;
  const res = await fetch(`/api${path}`, { method, headers, body: body !== undefined ? JSON.stringify(body) : undefined });
  if (!res.ok) {
    let detail = `${res.status} ${res.statusText}`;
    try {
      const j = await res.json();
      detail = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail);
    } catch { /* not JSON */ }
    throw new Error(detail);
  }
  return res.json();
}

export const api = {
  meta: () => request("/meta"),
  admins: () => request("/admins"),
  overview: (f) => request(`/overview${qs(f)}`),
  breakdown: (f) => request(`/sentiment-breakdown${qs(f)}`),
  aspectSentiment: (f) => request(`/aspect-sentiment${qs(f)}`),
  products: (f) => request(`/products${qs(f)}`),
  timeline: (f) => request(`/timeline${qs(f)}`),
  comments: (f) => request(`/comments${qs(f)}`),
  comment: (id) => request(`/comments/${id}`),
  corrections: (f) => request(`/corrections${qs(f)}`),
  propose: (body) => request("/corrections", { method: "POST", body }),
  approve: (id) => request(`/corrections/${id}/approve`, { method: "POST" }),
  reject: (id, reject_reason) => request(`/corrections/${id}/reject`, { method: "POST", body: { reject_reason } }),
  // "the model was right" + the random accuracy check
  confirm: (commentId) => request(`/comments/${commentId}/confirm`, { method: "POST" }),
  auditSample: (n) => request("/review/audit-sample", { method: "POST", body: { n } }),
  auditSummary: () => request("/review/audit-summary"),
  // issues
  issues: (f) => request(`/issues${qs(f)}`),
  issue: (id) => request(`/issues/${id}`),
  issueCandidates: (f) => request(`/issue-candidates${qs(f)}`),
  createIssue: (body) => request("/issues", { method: "POST", body }),
  editIssue: (id, body) => request(`/issues/${id}`, { method: "PATCH", body }),
  setIssueStatus: (id, to_status, note) => request(`/issues/${id}/status`, { method: "POST", body: { to_status, note: note || null } }),
  addIssueComments: (id, comment_ids) => request(`/issues/${id}/comments`, { method: "POST", body: { comment_ids } }),
  removeIssueComment: (id, commentId) => request(`/issues/${id}/comments/${commentId}`, { method: "DELETE" }),
  // alerts
  alerts: (f) => request(`/alerts${qs(f)}`),
  acknowledgeAlert: (id, issue_id) => request(`/alerts/${id}/acknowledge`, { method: "POST", body: { issue_id: issue_id || null } }),
  dismissAlert: (id, reason) => request(`/alerts/${id}/dismiss`, { method: "POST", body: { reason: reason || null } }),
};