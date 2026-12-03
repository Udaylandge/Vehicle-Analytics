import { useEffect, useRef, useState } from "react";

export default function CountUp({ value }) {
  const target = Number(value) || 0;
  const prefersReduced =
    typeof window !== "undefined" &&
    window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  const [display, setDisplay] = useState(target);
  const prevRef = useRef(target);

  useEffect(() => {
    const start = prevRef.current;
    if (prefersReduced || start === target) {
      prevRef.current = target;
      return undefined;
    }

    const duration = 380;
    const t0 = performance.now();
    let rafId = 0;

    const step = (now) => {
      const progress = Math.min((now - t0) / duration, 1);
      const eased = 1 - Math.pow(1 - progress, 3);
      setDisplay(Math.round(start + (target - start) * eased));
      if (progress < 1) {
        rafId = requestAnimationFrame(step);
      } else {
        prevRef.current = target;
      }
    };

    rafId = requestAnimationFrame(step);
    return () => cancelAnimationFrame(rafId);
  }, [target, prefersReduced]);

  return <span>{(prefersReduced ? target : display).toLocaleString()}</span>;
}
