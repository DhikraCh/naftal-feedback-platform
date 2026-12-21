import { useEffect, useRef, useState, useCallback } from "react";

// Runs an async loader whenever `deps` change. Ignores answers that arrive after a newer request.
export function useLoad(loader, deps) {
  const [state, setState] = useState({ data: null, error: null, loading: true });
  const [tick, setTick] = useState(0);
  useEffect(() => {
    let live = true;
    setState((s) => ({ ...s, loading: true, error: null }));
    loader()
      .then((data) => live && setState({ data, error: null, loading: false }))
      .catch((error) => live && setState({ data: null, error: error.message, loading: false }));
    return () => { live = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, tick]);
  const reload = useCallback(() => setTick((t) => t + 1), []);
  return { ...state, reload };
}

// Tells you when an element scrolls into view. `run` goes up by one each time it comes back into view
// after having left it, so `key={run}` replays an animation. `seen` turns true on the first entry.
export function useReplay(threshold = 0.3) {
  const ref = useRef(null);
  const [state, setState] = useState({ run: 0, inView: true, seen: false });
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    if (!("IntersectionObserver" in window)) { setState({ run: 0, inView: true, seen: true }); return; }
    let wasOut = false;
    const io = new IntersectionObserver(([e]) => {
      if (e.isIntersecting) {
        const returning = wasOut;   // read now: the updater below runs later, after wasOut is reset
        wasOut = false;
        setState((s) => ({ run: returning ? s.run + 1 : s.run, inView: true, seen: true }));
      } else {
        wasOut = true;
        setState((s) => ({ ...s, inView: false }));
      }
    }, { threshold });
    io.observe(el);
    return () => io.disconnect();
  }, [threshold]);
  return [ref, state.run, state.inView, state.seen];
}