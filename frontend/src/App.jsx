import React, { useEffect, useMemo, useRef, useState } from "react";
import { NavLink, Navigate, Route, Routes, useLocation } from "react-router-dom";
import { api, getAdminId, setAdminId } from "./api";
import Atmosphere from "./components/Atmosphere.jsx";
import Intro from "./components/Intro.jsx";
import { AdminContext } from "./context";
import { useLoad } from "./hooks";
import Alerts from "./pages/Alerts.jsx";
import Comments from "./pages/Comments.jsx";
import Corrections from "./pages/Corrections.jsx";
import Dashboard from "./pages/Dashboard.jsx";
import Issues from "./pages/Issues.jsx";
import Review from "./pages/Review.jsx";

const THEME_KEY = "naftal.theme";
const readTheme = () => {
  try {
    const saved = localStorage.getItem(THEME_KEY);
    if (saved === "light" || saved === "dark") return saved;
  } catch { /* storage blocked */ }
  return window.matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark";
};

// A fuel drop with a flame cut into it.
const Drop = () => (
  <svg className="drop" viewBox="0 0 32 40" aria-hidden="true">
    <path d="M16 1C16 1 3 16.5 3 26a13 13 0 0 0 26 0C29 16.5 16 1 16 1Z" fill="currentColor" />
    <path d="M16.5 14c.4 3.2-3.8 5.2-3.8 9.1a4 4 0 0 0 8 .4c0-2-1-3-1.6-4.2-.6-1.2-.7-3-.1-5.3Z" fill="var(--bg)" />
  </svg>
);

const PAGES = ["/dashboard", "/comments", "/review", "/corrections", "/issues", "/alerts"];

export default function App() {
  const meta = useLoad(() => api.meta(), []);
  const admins = useLoad(() => api.admins(), []);
  const overview = useLoad(() => api.overview({}), []);
  const [adminId, setId] = useState(getAdminId());
  const [toast, setToast] = useState("");
  const [theme, setTheme] = useState(readTheme);
  const location = useLocation();
  // keep the page we just left on screen while it slides out
  const [tracked, setTracked] = useState(location);
  const [leaving, setLeaving] = useState(null);
  if (tracked.pathname !== location.pathname) {
    setLeaving(tracked);
    setTracked(location);
  }
  useEffect(() => {
    if (!leaving) return;
    window.scrollTo(0, 0);
    const t = setTimeout(() => setLeaving(null), 900);
    return () => clearTimeout(t);
  }, [leaving]);
  const prevIdx = useRef(PAGES.indexOf(location.pathname));
  const idx = PAGES.indexOf(location.pathname);
  const dir = idx >= prevIdx.current ? "from-right" : "from-left";
  useEffect(() => { prevIdx.current = idx; });
  // "count" = opening screen is filling, "out" = curtain lifting, "done" = opening gone
  const [phase, setPhase] = useState(() => (window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "done" : "count"));
  useEffect(() => { document.documentElement.classList.toggle("intro-lock", phase === "count"); }, [phase]);

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    try { localStorage.setItem(THEME_KEY, theme); } catch { /* storage blocked */ }
  }, [theme]);

  const admin = useMemo(() => admins.data?.find((a) => String(a.id) === String(adminId)) || null, [admins.data, adminId]);
  useEffect(() => {
    if (!toast) return;
    const t = setTimeout(() => setToast(""), 3500);
    return () => clearTimeout(t);
  }, [toast]);

  const choose = (e) => { setId(e.target.value); setAdminId(e.target.value); };
  const today = new Date().toLocaleDateString("en-GB", { weekday: "long", day: "numeric", month: "long", year: "numeric" });

  const pages = (loc) => (
    <Routes location={loc}>
      <Route path="/" element={<Navigate to="/dashboard" replace />} />
      <Route path="/dashboard" element={<Dashboard meta={meta.data} />} />
      <Route path="/comments" element={<Comments meta={meta.data} />} />
      <Route path="/review" element={<Review meta={meta.data} onChanged={overview.reload} />} />
      <Route path="/corrections" element={<Corrections onChanged={overview.reload} />} />
      <Route path="/issues" element={<Issues meta={meta.data} onChanged={overview.reload} />} />
      <Route path="/alerts" element={<Alerts onChanged={overview.reload} />} />
    </Routes>
  );

  let content;
  if (meta.error || admins.error) {
    content = (
      <>
        <div className="page">
          <h1>The API is not answering</h1>
          <p className="error">{meta.error || admins.error}</p>
          <p className="deck">Start it from the project folder with <code>uvicorn app.api.main:app --reload --port 8000</code>, then reload this page.</p>
        </div>
      </>
    );
  } else if (!meta.data) {
    content = <div className="page"><p className="deck">Loading…</p></div>;
  } else {
    const o = overview.data;
    content = (
    <AdminContext.Provider value={{ admin, admins: admins.data || [], notify: setToast }}>
      <header className="masthead">
        <div className="mast-top">
          <span className="dateline">{today}, Algiers</span>
          <div className="who">
            <label>Acting as
              <select value={adminId} onChange={choose}>
                <option value="">Choose a person</option>
                {(admins.data || []).map((a) => <option key={a.id} value={a.id}>{a.full_name} ({a.role})</option>)}
              </select>
            </label>
            <button className="theme" onClick={() => setTheme(theme === "dark" ? "light" : "dark")}>
              {theme === "dark" ? "Daylight" : "Night"}
            </button>
          </div>
        </div>
        <div className="mast-main">
          <Drop />
          <span className="wordmark" aria-label="Naftal">
            {"Naftal".split("").map((c, i) => <span key={i} className="ch" aria-hidden="true" style={{ "--i": i }}>{c}</span>)}
          </span>
          <span className="tagline">What customers say at the pump</span>
        </div>
      </header>
      <nav className="sections" aria-label="Sections">
        <NavLink to="/dashboard">Overview</NavLink>
        <NavLink to="/comments">Comments</NavLink>
        <NavLink to="/review">Needs review{o?.needs_review ? <span className="count">{o.needs_review}</span> : null}</NavLink>
        <NavLink to="/corrections">Corrections{o?.pending_corrections ? <span className="count">{o.pending_corrections}</span> : null}</NavLink>
        <NavLink to="/issues">Issues{o?.open_issues ? <span className="count">{o.open_issues}</span> : null}</NavLink>
        <NavLink to="/alerts">Alerts{o?.open_alerts ? <span className="count">{o.open_alerts}</span> : null}</NavLink>
      </nav>
      {admins.data && admins.data.length === 0 && (
        <div className="page"><p className="notice">There is no admin account yet. Create one with <code>python -m app.db.seed_admin --email you@example.com --name "Your Name" --role admin</code>, then reload.</p></div>
      )}
      <main>
        <div className="stage">
          {leaving && (
            <div key={leaving.pathname} className={`slide out ${dir}`} aria-hidden="true">{pages(leaving)}</div>
          )}
          <div key={location.pathname} className={`slide in ${dir}`}>{pages(location)}</div>
        </div>
      </main>
      {toast && <div className="toast" role="status">{toast}</div>}
    </AdminContext.Provider>
    );
  }

  return (
    <>
      <Atmosphere light={theme === "light"} />
      {phase !== "count" && content}
      {phase !== "done" && (
        <Intro ready={Boolean(meta.data || meta.error)} onLift={() => setPhase("out")} onDone={() => setPhase("done")} />
      )}
    </>
  );
}