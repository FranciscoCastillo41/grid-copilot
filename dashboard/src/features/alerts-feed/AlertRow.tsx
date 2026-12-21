import type { components } from '@/gen/alerts-api';
import { alarmKey, processName, topTag } from '@/lib/incidents';
import { formatAgo, formatDateTime, formatDuration } from '@/lib/time';
import { AlarmGlyph } from '@/ui/AlarmGlyph';
import styles from './Row.module.css';

type Props = {
  incident: components['schemas']['Incident'];
  description: string | null;
  /** The plant's own time; null until its status is known, and then the opening time is shown instead of an age. */
  now: number | null;
  selected: boolean;
  grouped: boolean;
  onSelect: (id: string) => void;
};

const STATES = { open: 'New', acknowledged: 'Acked', cleared: 'Cleared', resolved: 'Resolved' } as const;

/** One alarm in the feed (DESIGN.md 8.2). */
export function AlertRow({ incident, description, now, selected, grouped, onSelect }: Props) {
  const tag = topTag(incident);
  const cleared = incident.end_reason !== undefined;
  const until = incident.end_ts_ms ?? now;
  const since = cleared ? (incident.end_ts_ms ?? incident.opened_ts_ms) : incident.opened_ts_ms;
  const isNew = incident.status === 'open';
  return (
    <button
      type="button"
      className={`${styles.row} ${isNew ? styles[alarmKey(incident.severity)] : ''} ${isNew ? styles.isNew : ''} ${grouped ? styles.grouped : ''}`}
      aria-current={selected}
      onClick={() => onSelect(incident.id)}
    >
      <AlarmGlyph alarm={alarmKey(incident.severity)} cleared={cleared} />
      <span className={styles.lines}>
        <span className={styles.line}>
          <span className={styles.title}>
            <span className={styles.tag}>{tag ?? 'No tag'}</span> {description}
          </span>
          <time
            className={styles.time}
            dateTime={new Date(since).toISOString()}
            title={formatDateTime(since)}
          >
            {now === null ? formatDateTime(since) : formatAgo(now - since)}
          </time>
        </span>
        <span className={styles.line}>
          <span className={styles.place}>
            {incident.plant} · {processName(tag)}
            {until === null ? '' : ` · ${formatDuration(until - incident.start_ts_ms)}`}
          </span>
          <span className={styles.state}>{STATES[incident.status]}</span>
        </span>
      </span>
    </button>
  );
}
