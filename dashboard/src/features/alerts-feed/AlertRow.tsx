import type { components } from '@/gen/alerts-api';
import type { Silence } from '@/lib/freshness';
import { alarmKey, processName, topTag } from '@/lib/incidents';
import { formatAgo, formatDuration, type PlantTime } from '@/lib/time';
import { AlarmGlyph } from '@/ui/AlarmGlyph';
import styles from './Row.module.css';

type Props = {
  incident: components['schemas']['Incident'];
  description: string | null;
  /** The plant's own time; null until its status is known, and then the opening time is shown instead of an age. */
  now: number | null;
  /** How its plant's times are written. */
  time: PlantTime;
  /** Set when the plant's data or the live stream has stopped: nothing may be counted from what was last heard. */
  silence: Silence | null;
  selected: boolean;
  grouped: boolean;
  onSelect: (id: string) => void;
};

const STATES = {
  open: 'New',
  acknowledged: 'Acknowledged',
  cleared: 'Cleared',
  resolved: 'Resolved',
} as const;

/** One alarm in the feed (DESIGN.md 8.2). Its state shows in its section, weight, bar and mark, and is read aloud. */
export function AlertRow({ incident, description, now, time, silence, selected, grouped, onSelect }: Props) {
  const tag = topTag(incident);
  const cleared = incident.end_reason !== undefined;
  const since = cleared ? (incident.end_ts_ms ?? incident.opened_ts_ms) : incident.opened_ts_ms;
  const clockShown = now === null || silence !== null;
  // A plant that has stopped does not say what day it is there now, so its rows give the date.
  const today = silence?.kind === 'plant' ? null : now;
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
            title={`${time.dateTime(since)}${time.whose ? `, ${time.whose}` : ''}`}
          >
            {clockShown ? time.moment(since, today) : formatAgo(now - since)}
          </time>
        </span>
        <span className={styles.line}>
          <span className={styles.place}>
            {silence && !cleared ? <AlarmGlyph alarm="stale" /> : null} {incident.plant} · {processName(tag)}
            {clockShown && time.whose ? ` · ${time.whose}` : ''}
          </span>
          {incident.end_ts_ms === undefined ? null : (
            <span className={styles.time}>
              lasted {formatDuration(incident.end_ts_ms - incident.start_ts_ms)}
            </span>
          )}
          <span className="visually-hidden">{STATES[incident.status]}</span>
        </span>
      </span>
    </button>
  );
}
