import type { AlarmKey } from '@/lib/incidents';
import { AlarmGlyph } from '@/ui/AlarmGlyph';
import styles from './AlarmSpan.module.css';

type Span = { from: number; to: number };
type Props = { alarm: AlarmKey; cleared: boolean; range: Span; span: Span };

/** Under the time axis: when the alarm lasted, as a bar in its colour that starts with its glyph (DESIGN.md 8.4). */
export function AlarmSpan({ alarm, cleared, range, span }: Props) {
  const share = (ms: number) => (100 * Math.max(0, ms)) / (range.to - range.from);
  const place = { left: `${share(span.from - range.from)}%`, width: `${share(span.to - span.from)}%` };
  return (
    <div className={styles.track} aria-hidden="true">
      <div className={`${styles.span} ${cleared ? '' : styles[alarm]}`} style={place}>
        <AlarmGlyph alarm={alarm} cleared={cleared} />
      </div>
    </div>
  );
}
