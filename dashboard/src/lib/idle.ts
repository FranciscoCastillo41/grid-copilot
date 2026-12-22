/** A browser that is never idle still has to draw. */
const MAX_WAIT_MS = 500;

/** Runs `work` when nothing more urgent waits, and returns how to call it off. Safari has no idle callback. */
export function whenIdle(work: () => void): () => void {
  if (typeof requestIdleCallback === 'undefined') {
    const timer = setTimeout(work);
    return () => clearTimeout(timer);
  }
  const waiting = requestIdleCallback(work, { timeout: MAX_WAIT_MS });
  return () => cancelIdleCallback(waiting);
}
