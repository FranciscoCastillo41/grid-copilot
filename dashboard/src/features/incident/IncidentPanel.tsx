import type { Ref } from 'react';
import type { components } from '@/gen/alerts-api';
import { whatHappened } from '@/lib/describe';
import { alarmKey, processName, topTag } from '@/lib/incidents';
import { shortcuts } from '@/lib/shortcuts';
import { formatDateTime } from '@/lib/time';
import { AlarmGlyph } from '@/ui/AlarmGlyph';
import { Button } from '@/ui/Button';
import { Message } from '@/ui/Message';
import { History } from './History';
import styles from './IncidentPanel.module.css';
import { TagReadings } from './TagReadings';

type Schemas = components['schemas'];
type Props = {
  incident: Schemas['Incident'];
  tags: ReadonlyMap<string, Schemas['Tag']> | undefined;
  /** The plant's own time, or null while unknown. */
  now: number | null;
  headingRef: Ref<HTMLHeadingElement>;
  onAcknowledge: () => void;
};

const PRIORITY = { high: 'HIGH', low: 'LOW' } as const;
const states = (incident: Schemas['Incident']) =>
  ({
    open: 'New, nobody has acknowledged it',
    acknowledged: `Acknowledged by ${incident.acknowledged_by ?? 'an operator'}`,
    cleared: incident.acknowledged
      ? `Cleared, acknowledged by ${incident.acknowledged_by ?? 'an operator'}`
      : 'Cleared, never acknowledged',
    resolved: `Resolved by ${incident.resolved_by ?? 'an operator'}`,
  })[incident.status];

/** One incident: what happened, where, and what has been done about it (DESIGN.md 8.3). */
export function IncidentPanel({ incident, tags, now, headingRef, onAcknowledge }: Props) {
  const tag = topTag(incident);
  const readings = incident.evidence?.top_tags ?? [];
  return (
    <section className={styles.panel} aria-label="Incident">
      <header className={styles.header}>
        <div className={styles.titles}>
          <h2 className={styles.title} ref={headingRef} tabIndex={-1}>
            <AlarmGlyph alarm={alarmKey(incident.severity)} cleared={incident.end_reason !== undefined} />{' '}
            <span className={styles.priority}>{PRIORITY[incident.severity]}</span>{' '}
            <span className={styles.tag}>{tag ?? 'No tag'}</span> {tags?.get(tag ?? '')?.description}
          </h2>
          <p className={styles.meta}>
            {incident.plant} · {processName(tag)} · since{' '}
            <time dateTime={new Date(incident.start_ts_ms).toISOString()}>
              {formatDateTime(incident.start_ts_ms)}
            </time>
          </p>
          <p className={styles.meta}>{states(incident)}</p>
        </div>
        <Button
          shortcut={shortcuts.acknowledge.keys}
          disabled={incident.acknowledged || incident.status !== 'open'}
          onClick={onAcknowledge}
        >
          Acknowledge
        </Button>
      </header>
      <div className={styles.body}>
        <section>
          <h3 className={styles.heading}>What happened</h3>
          <p className={styles.prose}>{whatHappened(incident, now)}</p>
        </section>
        <section>
          <h3 className={styles.heading}>Where</h3>
          {readings.length > 0 ? (
            <TagReadings readings={readings} tags={tags} />
          ) : (
            <Message>The detector had no score at that second, so no tag stands out.</Message>
          )}
        </section>
        <section>
          <h3 className={styles.heading}>History</h3>
          <History id={incident.id} />
        </section>
      </div>
    </section>
  );
}
