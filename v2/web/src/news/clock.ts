import { useEffect, useState } from 'react';

/** The time now in milliseconds, read again every `step`; a pinned one (a screenshot's) stands still. */
export function useNow(step: number, pinned: number | null): number {
  const [now, setNow] = useState(() => pinned ?? Date.now());
  useEffect(() => {
    setNow(pinned ?? Date.now());
    if (pinned !== null) return;
    const t = setInterval(() => setNow(Date.now()), step);
    return () => clearInterval(t);
  }, [step, pinned]);
  return now;
}
