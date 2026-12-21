import React, { useEffect, useState } from "react";

// A fuel gauge for customer mood. E = every comment negative, F = every comment positive.
// `net` runs from -1 to +1 (positive share minus negative share).
const CX = 170, CY = 168, R = 138;
const pt = (v, r) => {
  const a = Math.PI * (1 - v);               // v = 0 -> left (E), v = 1 -> right (F)
  return [CX + r * Math.cos(a), CY - r * Math.sin(a)];
};
const arc = (v0, v1, r) => {
  const [x0, y0] = pt(v0, r), [x1, y1] = pt(v1, r);
  return `M ${x0.toFixed(2)} ${y0.toFixed(2)} A ${r} ${r} 0 0 1 ${x1.toFixed(2)} ${y1.toFixed(2)}`;
};

export default function Gauge({ net, active = true }) {
  const value = Math.max(0, Math.min(1, ((net ?? 0) + 1) / 2));
  const target = -90 + 180 * value;          // needle angle, 0deg = straight up
  const [angle, setAngle] = useState(-90);   // starts parked on E, then sweeps to the reading
  useEffect(() => {
    if (!active) { setAngle(-90); return; }       // scrolled away: park on E, ready to sweep again
    const t = setTimeout(() => setAngle(target), 450);
    return () => clearTimeout(t);
  }, [target, active]);

  const ticks = Array.from({ length: 21 }, (_, i) => i / 20);
  return (
    <figure className="gauge">
      <svg viewBox="0 0 340 214" role="img" aria-label={`Customer mood gauge, net ${Math.round((net ?? 0) * 100)} on a scale from -100 to +100`}>
        <path d={arc(0, 1, R + 14)} className="g-bezel" />
        <path d={arc(0, 0.34, R)} className="g-zone g-neg" />
        <path d={arc(0.34, 0.66, R)} className="g-zone g-neu" />
        <path d={arc(0.66, 1, R)} className="g-zone g-pos" />
        {ticks.map((v, i) => {
          const major = i % 10 === 0, mid = i % 5 === 0;
          const [x0, y0] = pt(v, R - 10), [x1, y1] = pt(v, R - (major ? 34 : mid ? 26 : 19));
          return <line key={i} x1={x0} y1={y0} x2={x1} y2={y1} className={major ? "g-tick g-major" : "g-tick"} />;
        })}
        <text x={pt(0, R - 56)[0]} y={pt(0, R - 56)[1] + 6} className="g-letter" textAnchor="middle">E</text>
        <text x={pt(1, R - 56)[0]} y={pt(1, R - 56)[1] + 6} className="g-letter" textAnchor="middle">F</text>
        <text x={CX} y={CY - R + 62} className="g-half" textAnchor="middle">½</text>
        <g className="g-needle-wrap" style={{ transform: `rotate(${angle}deg)`, transformOrigin: `${CX}px ${CY}px` }}>
          <g className="g-needle">
            <polygon points={`${CX - 4},${CY} ${CX},${CY - R + 6} ${CX + 4},${CY}`} className="g-pointer" />
            <line x1={CX} y1={CY} x2={CX} y2={CY + 22} className="g-tail" />
          </g>
        </g>
        <circle cx={CX} cy={CY} r="11" className="g-hub" />
        <circle cx={CX} cy={CY} r="3.5" className="g-hub-dot" />
      </svg>
    </figure>
  );
}