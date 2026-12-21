import styles from './Skeleton.module.css';

type Props = { rows: number; label: string };

/** Static rows at the height of the real ones, so nothing moves when data lands. Never animated. */
export function Skeleton({ rows, label }: Props) {
  return (
    <div role="status" aria-label={label}>
      {Array.from({ length: rows }, (_, row) => (
        // biome-ignore lint/suspicious/noArrayIndexKey: identical placeholders with no identity
        <div key={row} className={styles.row}>
          <span className={styles.bar} />
        </div>
      ))}
    </div>
  );
}
