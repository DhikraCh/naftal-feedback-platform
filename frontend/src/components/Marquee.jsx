import React, { useEffect, useRef } from "react";

// A strip of outlined words (your aspects) that drifts sideways. Scrolling speeds it up and
// makes it follow the scroll direction, with a slight lean. Still if motion is reduced.
const cap = (s) => s.charAt(0).toUpperCase() + s.slice(1);

export default function Marquee({ words }) {
  const wrap = useRef(null);
  const track = useRef(null);

  useEffect(() => {
    const el = track.current, box = wrap.current;
    if (!el || !box || window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    let x = 0, dir = -1, boost = 0, last = window.scrollY, raf = 0, visible = true;
    const io = new IntersectionObserver(([e]) => { visible = e.isIntersecting; }, { threshold: 0 });
    io.observe(box);
    const loop = () => {
      raf = requestAnimationFrame(loop);
      const y = window.scrollY, dy = y - last; last = y;
      if (!visible) return;
      boost += (Math.min(Math.abs(dy), 90) - boost) * 0.12;
      if (Math.abs(dy) > 1) dir = dy > 0 ? -1 : 1;
      const half = el.scrollWidth / 2;
      x += dir * (0.7 + boost * 0.55);
      if (x <= -half) x += half;
      if (x > 0) x -= half;
      el.style.transform = `translate3d(${x}px,0,0) skewX(${(-dir * boost * 0.12).toFixed(2)}deg)`;
    };
    raf = requestAnimationFrame(loop);
    return () => { cancelAnimationFrame(raf); io.disconnect(); };
  }, [words.length]);

  const run = Array.from({ length: 4 }, () => words).flat();
  return (
    <div className="marquee" ref={wrap} aria-hidden="true">
      <div className="marquee-track" ref={track}>
        {run.map((w, i) => (
          <span key={i} className="m-item"><span className="m-word">{cap(w)}</span><span className="m-sep">/</span></span>
        ))}
      </div>
    </div>
  );
}