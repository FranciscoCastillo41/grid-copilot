import styles from './ValueBar.module.css';

type Props = { value: number; low: number; high: number; label: string };

/** A reading against its normal band. The scale always shows both, so distance from normal is what stands out. */
export function ValueBar({ value, low, high, label }: Props) {
  const band = high - low;
  const from = Math.min(low - band / 2, value - band / 4);
  const to = Math.max(high + band / 2, value + band / 4);
  const at = (x: number) => (100 * (x - from)) / (to - from);
  return (
    <svg className={styles.bar} viewBox="0 0 100 16" preserveAspectRatio="none" role="img" aria-label={label}>
      <line className={styles.axis} x1="0" x2="100" y1="8" y2="8" />
      <rect className={styles.band} x={at(low)} width={at(high) - at(low)} y="2" height="12" />
      <line className={styles.marker} x1={at(value)} x2={at(value)} y1="0" y2="16" />
    </svg>
  );
}
