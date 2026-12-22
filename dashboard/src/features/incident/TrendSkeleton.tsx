import styles from './TrendStrips.module.css';

type Props = { strips: number };

/** Holds the room the strips will take, so what is under them does not move when they arrive. */
export function TrendSkeleton({ strips }: Props) {
  return (
    <div className={styles.waiting} role="status" aria-label="Loading trend">
      {Array.from({ length: strips }, (_, strip) => (
        // biome-ignore lint/suspicious/noArrayIndexKey: identical placeholders with no identity
        <div key={strip} className={styles.placeholder}>
          <span className={styles.bar} />
        </div>
      ))}
      <div className={styles.rest} />
    </div>
  );
}
