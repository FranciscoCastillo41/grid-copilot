import type { components } from '@/gen/alerts-api';
import { deviation } from '@/lib/describe';
import { formatReading } from '@/lib/format';
import type { AlarmKey } from '@/lib/incidents';
import { AlarmGlyph } from '@/ui/AlarmGlyph';
import { ValueBar } from '@/ui/ValueBar';
import styles from './Instrument.module.css';

type Props = {
  known: components['schemas']['Tag'];
  /** Undefined when it has said nothing lately. */
  value: number | undefined;
  /** The worst alarm this tag leads. */
  alarm: AlarmKey | undefined;
  onOpen: () => void;
};

/** One instrument on the diagram: its tag, its reading, and where that is against normal. Opens the tag. */
export function Instrument({ known, value, alarm, onOpen }: Props) {
  const place = deviation({ ...known, value });
  /** The only switches on the drawing are the pumps' running states (DESIGN.md 2.4). */
  const isPump = known.unit === 'boolean';
  const reading = isPump ? (value === 0 ? 'STOPPED' : 'RUNNING') : formatReading(value ?? 0, known.unit);
  return (
    <button
      type="button"
      className={styles.instrument}
      title={known.description ?? undefined}
      onClick={onOpen}
    >
      <span className={styles.tag}>
        {known.tag} {alarm ? <AlarmGlyph alarm={alarm} /> : null}
      </span>{' '}
      <span className={isPump ? styles.state : place && !place.inBand ? styles.off : undefined}>
        {value === undefined ? 'No reading' : reading}
      </span>{' '}
      {place ? (
        <ValueBar
          value={place.value}
          low={place.low}
          high={place.high}
          label={`Normal ${formatReading(place.low, null)} to ${formatReading(place.high, known.unit)}`}
        />
      ) : null}
    </button>
  );
}
