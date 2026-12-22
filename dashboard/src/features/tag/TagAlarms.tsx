import { verdicts } from '@/lib/describe';
import { alarmKey } from '@/lib/incidents';
import { formatDuration } from '@/lib/time';
import { AlarmGlyph } from '@/ui/AlarmGlyph';
import { Failure } from '@/ui/Failure';
import { usePlantTime } from '@/ui/plantTime';
import { Skeleton } from '@/ui/Skeleton';
import styles from './TagAlarms.module.css';
import type { useTagAlarms } from './useTagAlarms';

type Props = {
  tag: string;
  alarms: ReturnType<typeof useTagAlarms>;
  /** The plant's own time, or null while unknown or frozen: nothing may be said about now then. */
  now: number | null;
  onSelect: (id: string) => void;
};

const SHOWN = 10;

/** Every alarm this tag stood out in, and what people made of it. Each one opens. */
export function TagAlarms({ tag, alarms, now, onSelect }: Props) {
  const time = usePlantTime();
  const { list, loading, error, more, retry } = alarms;
  return (
    <section>
      <h3 className={styles.heading}>Its alarms</h3>
      {error ? <Failure title="Resolved alarms could not be loaded" error={error} onRetry={retry} /> : null}
      {loading && !error ? <Skeleton rows={2} label="Loading its alarms" /> : null}
      <ul className={styles.list}>
        {list.slice(0, SHOWN).map((incident) => (
          <li key={incident.id}>
            <button type="button" className={styles.alarm} onClick={() => onSelect(incident.id)}>
              <AlarmGlyph alarm={alarmKey(incident.severity)} cleared={incident.end_reason !== undefined} />
              <span className={styles.when}>{time.moment(incident.start_ts_ms, now)}</span>
              <span className={styles.outcome}>
                {incident.end_ts_ms === undefined
                  ? now === null
                    ? 'No end recorded'
                    : 'Still in alarm'
                  : `Lasted ${formatDuration(incident.end_ts_ms - incident.start_ts_ms)}`}
                {incident.verdict ? ` · ${verdicts[incident.verdict]}` : ''}
              </span>
            </button>
          </li>
        ))}
      </ul>
      {!loading && !error && list.length === 0 ? (
        <p className={styles.note}>
          {tag} has not stood out in any alarm{more ? ' looked through' : ''}.
        </p>
      ) : null}
      {list.length > SHOWN || more ? (
        <p className={styles.note}>
          {list.length > SHOWN ? `The newest ${SHOWN} of ${list.length}. ` : ''}
          {more ? 'Older resolved alarms are not included.' : ''}
        </p>
      ) : null}
    </section>
  );
}
