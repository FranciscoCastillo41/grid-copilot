import type { KeyboardEvent, ReactNode } from 'react';
import { readingAt, type Strip } from '@/lib/trend';
import { usePlantTime } from './plantTime';
import styles from './TimePointer.module.css';

type Props = {
  strips: readonly Strip[];
  times: readonly number[];
  pointed: number | null;
  onPoint: (ms: number | null) => void;
  /** What it says while nothing is pointed at. */
  children: ReactNode;
};

const MINUTE = 60_000;

/** The line under the strips: says which second is pointed at, and moves it from the keyboard. */
export function TimePointer({ strips, times, pointed, onPoint, children }: Props) {
  const time = usePlantTime();
  const last = times.length - 1;
  const at = times[pointed ?? last];
  const [first = 0, second = first + MINUTE] = times;
  const minute = Math.max(1, Math.round(MINUTE / (second - first)));

  const onKeyDown = (event: KeyboardEvent) => {
    // With these the arrows are the browser's: back, forward, the end of a page.
    if (event.altKey || event.ctrlKey || event.metaKey) return;
    const by = event.shiftKey ? minute : 1;
    const from = pointed ?? last;
    const step = {
      ArrowLeft: Math.max(0, from - by),
      ArrowRight: Math.min(last, from + by),
      Home: 0,
      End: last,
      Escape: null,
    }[event.key];
    // Escape with nothing pointed at still leaves the incident, as it does everywhere else.
    if (step === undefined || (step === null && pointed === null)) return;
    event.preventDefault();
    onPoint(step === null ? null : (times[step] ?? null));
  };

  return (
    <div
      className={styles.pointer}
      role="slider"
      tabIndex={0}
      aria-label="Second to read"
      aria-valuemin={0}
      aria-valuemax={last}
      aria-valuenow={pointed ?? last}
      aria-valuetext={[
        at === undefined ? 'No readings' : time.clock(at),
        ...strips.map((strip) => `${strip.name} ${readingAt(strip, pointed ?? last) ?? 'no reading'}`),
      ].join(', ')}
      onKeyDown={onKeyDown}
    >
      {pointed === null || at === undefined ? children : `Readings at ${time.clock(at)}.`}
    </div>
  );
}
