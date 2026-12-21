import { AlarmGlyph } from './AlarmGlyph';
import styles from './StaleBanner.module.css';

type Props = { what: string; detail: string };

/** Spans a panel whose data has stopped (DESIGN.md 8.8). The data below stays, never shown as if live. */
export function StaleBanner({ what, detail }: Props) {
  return (
    <div className={styles.banner} role="status">
      <AlarmGlyph alarm="stale" />
      <div>
        <p className={styles.what}>
          <strong>STALE</strong> {what}
        </p>
        <p className={styles.detail}>{detail}</p>
      </div>
    </div>
  );
}
