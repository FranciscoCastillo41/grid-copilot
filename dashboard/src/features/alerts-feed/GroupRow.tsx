import type { components } from '@/gen/alerts-api';
import { alarmKey, processName, topTag } from '@/lib/incidents';
import { AlarmGlyph } from '@/ui/AlarmGlyph';
import styles from './Row.module.css';

type Incident = components['schemas']['Incident'];
type Props = {
  incidents: readonly Incident[];
  expanded: boolean;
  selected: boolean;
  onToggle: () => void;
};

/** Alarms from one plant and process during a burst, as one row that opens in place. */
export function GroupRow({ incidents, expanded, selected, onToggle }: Props) {
  const first = incidents[0];
  if (!first) return null;
  const high = incidents.filter((i) => i.severity === 'high').length;
  const low = incidents.length - high;
  const isNew = first.status === 'open';
  const counts = [high > 0 ? `${high} high` : '', low > 0 ? `${low} low` : ''].filter(Boolean).join(', ');
  return (
    <button
      type="button"
      className={`${styles.row} ${isNew ? styles[alarmKey(first.severity)] : ''} ${isNew ? styles.isNew : ''}`}
      aria-current={selected}
      aria-expanded={expanded}
      onClick={onToggle}
    >
      <AlarmGlyph alarm={alarmKey(first.severity)} cleared={first.end_reason !== undefined} />
      <span className={styles.lines}>
        <span className={styles.line}>
          <span className={styles.title}>
            {processName(topTag(first))}: {incidents.length} alarms
          </span>
          <span className={styles.time}>{expanded ? 'Hide' : 'Show'}</span>
        </span>
        <span className={styles.line}>
          <span className={styles.place}>
            {first.plant} · {counts}
          </span>
        </span>
      </span>
    </button>
  );
}
