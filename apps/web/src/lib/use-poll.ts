"use client";

import { useEffect, useRef, useState } from "react";

export type Poll<T> = { data: T | null; failed: boolean };

/**
 * Calls `load` now and every `ms` while the tab is visible; a hidden tab stops polling and a
 * visible one resumes at once. `load` returning null means "failed" (the last data is kept).
 * Changing `key` starts over (e.g. a new timeframe).
 */
export function usePoll<T>(load: () => Promise<T | null>, ms: number, key: string): Poll<T> {
  // Results are tagged with the key they were loaded for, so a new key starts empty.
  const [state, setState] = useState<Poll<T> & { key: string }>({ key, data: null, failed: false });
  const latest = useRef(load);
  useEffect(() => {
    latest.current = load;
  });

  useEffect(() => {
    let stopped = false;
    let timer: ReturnType<typeof setTimeout> | undefined;

    async function tick() {
      clearTimeout(timer);
      if (document.hidden) return; // resumed by the visibility listener
      const result = await latest.current().catch(() => null);
      if (stopped) return;
      setState((s) => {
        const data = s.key === key ? s.data : null;
        return result === null ? { key, data, failed: true } : { key, data: result, failed: false };
      });
      timer = setTimeout(tick, ms);
    }
    const onVisible = () => {
      if (!document.hidden) void tick();
    };
    document.addEventListener("visibilitychange", onVisible);
    void tick();
    return () => {
      stopped = true;
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [ms, key]);

  return state.key === key ? { data: state.data, failed: state.failed } : { data: null, failed: false };
}
