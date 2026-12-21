import React, { useEffect, useRef, useState } from "react";

// Opening sequence: the screen fills with fuel while a counter runs to 100, then a two-layer curtain lifts.
// It waits (at 99) until the first data has arrived, so the page underneath is ready when the curtain rises.
const MIN_MS = 2000;      // shortest time the fill takes
const MAX_WAIT_MS = 8000; // never block the page longer than this
const HOLD_MS = 320;      // a beat on the full tank before lifting
const LIFT_MS = 1250;     // how long the curtain animation lasts

function Scene({ n, tone }) {
  return (
    <div className={`scene scene-${tone}`}>
      <div className="scene-top"><span>Naftal feedback intelligence</span><span>Algiers</span></div>
      <div className="scene-word" aria-hidden="true">Naftal</div>
      <div className="scene-bottom">
        <span className="scene-note">{n < 100 ? "Filling up" : "Full tank"}</span>
        <span className="scene-count"><b>{String(n).padStart(3, "0")}</b><i>%</i></span>
      </div>
    </div>
  );
}

export default function Intro({ ready, onLift, onDone }) {
  const [n, setN] = useState(0);
  const [out, setOut] = useState(false);
  const readyRef = useRef(ready);
  const liftedRef = useRef(false);
  readyRef.current = ready;

  useEffect(() => {
    let raf, holdTimer, doneTimer;
    const t0 = performance.now();
    const lift = () => {
      if (liftedRef.current) return;
      liftedRef.current = true;
      cancelAnimationFrame(raf); clearTimeout(holdTimer);
      setN(100); setOut(true); onLift();
      doneTimer = setTimeout(onDone, LIFT_MS);
    };
    const tick = (now) => {
      const k = Math.min(1, (now - t0) / MIN_MS);
      const eased = 1 - Math.pow(1 - k, 2.4);               // quick start, slow finish
      if (k >= 1 && (readyRef.current || now - t0 > MAX_WAIT_MS)) {
        setN(100);
        holdTimer = setTimeout(lift, HOLD_MS);
        return;
      }
      setN(Math.min(99, Math.floor(eased * 100)));
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    const skip = (e) => { if (e.type === "keydown" && e.key !== "Enter" && e.key !== "Escape" && e.key !== " ") return; lift(); };
    window.addEventListener("keydown", skip);
    window.addEventListener("pointerdown", skip);
    return () => {
      cancelAnimationFrame(raf); clearTimeout(holdTimer); clearTimeout(doneTimer);
      window.removeEventListener("keydown", skip);
      window.removeEventListener("pointerdown", skip);
    };
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <div className={`intro ${out ? "out" : ""}`} role="status" aria-label="Loading Naftal feedback intelligence">
      <div className="intro-trail" />
      <div className="intro-main">
        <Scene n={n} tone="light" />
        <div className="liquid" style={{ height: `${n}%` }}>
          <div className="liquid-inner"><Scene n={n} tone="dark" /></div>
        </div>
      </div>
    </div>
  );
}