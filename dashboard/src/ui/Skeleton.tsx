import styles from './Skeleton.module.css';

type Props = { rows: number; label: string /** Rows as high as the alarm feed's. */; tall?: boolean };

/** Static rows at the height of the real ones, so nothing moves when data lands. Never animated. */
export function Skeleton({ rows, label, tall = false }: Props) {
  return (
    <div role="status" aria-label={label}>
      {Array.from({ length: rows }, (_, row) => (
        // biome-ignore lint/suspicious/noArrayIndexKey: identical placeholders with no identity
        <div key={row} className={`${styles.row} ${tall ? styles.tall : ''}`}>
          <span className={styles.bar} />
        </div>
      ))}
    </div>
  );
}
