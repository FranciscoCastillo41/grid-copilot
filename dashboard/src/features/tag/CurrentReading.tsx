import type { components } from '@/gen/alerts-api';
import { deviation } from '@/lib/describe';
import { formatSigma, formatValue } from '@/lib/format';
import { readingAt, type Strip } from '@/lib/trend';
import { usePlantTime } from '@/ui/plantTime';
import { ValueBar } from '@/ui/ValueBar';
import styles from './CurrentReading.module.css';

type Props = {
  strip: Strip;
  known: components['schemas']['Tag'] | undefined;
  /** The step to read. */
  step: number;
  /** When that step was, plant time in ms. */
  at: number | undefined;
};

/** One reading, large, against what is normal for the tag. It follows the second pointed at. */
export function CurrentReading({ strip, known, step, at }: Props) {
  const time = usePlantTime();
  const text = readingAt(strip, step);
  const [low, high] = [strip.min[step] ?? 0, strip.max[step] ?? 0];
  const mean = known?.normal_mean ?? 0;
  // A step can span several seconds: judge the one furthest from normal.
  const value = Math.abs(high - mean) >= Math.abs(low - mean) ? high : low;
  const place = text === null ? null : deviation({ ...known, value });
  const normal = place ? `Normal ${formatValue(place.low)} to ${formatValue(place.high)}${strip.unit}` : null;
  return (
    <div className={styles.reading}>
      <div className={styles.taken}>
        <p className={styles.value}>{text ?? 'No reading'}</p>
        <p className={styles.at}>{at === undefined ? '' : `at ${time.clock(at)}`}</p>
      </div>
      {place && normal ? (
        <div className={styles.normal}>
          <ValueBar value={place.value} low={place.low} high={place.high} label={`${text}; ${normal}`} />
          <p className={styles.note}>
            {normal}
            <span className={styles.sigmas}>{formatSigma(place.sigmas)}</span>
          </p>
        </div>
      ) : (
        <p className={styles.note}>{strip.band || !known ? '' : 'No normal range is known for it'}</p>
      )}
    </div>
  );
}
