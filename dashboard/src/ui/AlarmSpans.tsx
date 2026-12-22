import type { CSSProperties } from 'react';
import type { AlarmKey } from '@/lib/incidents';
import type { Span } from '@/lib/trend';
import { AlarmGlyph } from './AlarmGlyph';
import styles from './AlarmSpans.module.css';

type AlarmBar = Span & { id: string; alarm: AlarmKey; cleared: boolean };
/** What is drawn last lies on top: where marks touch, the most urgent one shows. */
const urgency = ({ alarm, cleared }: AlarmBar) => (cleared ? 0 : alarm === 'p2' ? 1 : 2);

type Props = { alarms: readonly AlarmBar[]; range: Span };

/** Under the time axis: when each alarm lasted, as a bar in its colour that starts with its glyph (DESIGN.md 8.4). */
export function AlarmSpans({ alarms, range }: Props) {
  const share = (ms: number) =>
    (100 * Math.min(Math.max(0, ms - range.from), range.to - range.from)) / (range.to - range.from);
  return (
    <div className={styles.track} aria-hidden="true">
      {alarms
        .toSorted((a, b) => urgency(a) - urgency(b))
        .map(({ id, alarm, cleared, from, to }) => (
          <div
            key={id}
            className={`${styles.span} ${cleared ? '' : styles[alarm]}`}
            style={{ '--from': `${share(from)}%`, width: `${share(to) - share(from)}%` } as CSSProperties}
          >
            <AlarmGlyph alarm={alarm} cleared={cleared} />
          </div>
        ))}
    </div>
  );
}
