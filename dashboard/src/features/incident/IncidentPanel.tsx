import type { ReactNode, Ref } from 'react';
import type { components } from '@/gen/alerts-api';
import { verdicts, whatHappened } from '@/lib/describe';
import { alarmKey, readingsAt, topTag } from '@/lib/incidents';
import { formatDuration } from '@/lib/time';
import { AlarmGlyph } from '@/ui/AlarmGlyph';
import { Message } from '@/ui/Message';
import { PaneBoundary } from '@/ui/PaneBoundary';
import { PlantProcess } from '@/ui/PlantProcess';
import { usePlantTime } from '@/ui/plantTime';
import { FailedChecks } from './FailedChecks';
import { History } from './History';
import styles from './IncidentPanel.module.css';
import { TagReadings } from './TagReadings';
import { Trend } from './Trend';

type Schemas = components['schemas'];
type Props = {
  incident: Schemas['Incident'];
  tags: ReadonlyMap<string, Schemas['Tag']> | undefined;
  /** The plant's own time, or null while unknown or frozen: nothing may be counted from it then. */
  now: number | null;
  /** The plant's last frame, once no more will come. */
  endedAt: number | null;
  /** Said above everything else when what follows may be out of date. */
  warning: ReactNode;
  headingRef: Ref<HTMLHeadingElement>;
  trendRef: Ref<HTMLHeadingElement>;
  actions: ReactNode;
  onOpenTag: (tag: string) => void;
  /** Opens the diagram of the process it is in. */
  onOpenDiagram: () => void;
};

const PRIORITY = { high: 'HIGH', low: 'LOW' } as const;
const states = (incident: Schemas['Incident']) =>
  ({
    open: 'Not acknowledged',
    acknowledged: `Acknowledged by ${incident.acknowledged_by ?? 'an operator'}`,
    cleared: incident.acknowledged
      ? `Cleared, acknowledged by ${incident.acknowledged_by ?? 'an operator'}`
      : 'Cleared, never acknowledged',
    resolved: `Resolved by ${incident.resolved_by ?? 'an operator'}`,
  })[incident.status];

/** One incident: what happened, where, and what has been done about it (DESIGN.md 8.3). */
export function IncidentPanel(props: Props) {
  const time = usePlantTime();
  const { incident, tags, now, endedAt, warning, actions, headingRef, trendRef } = props;
  const { onOpenTag, onOpenDiagram } = props;
  const tag = topTag(incident);
  const readings = incident.evidence?.top_tags ?? [];
  const checks = incident.evidence?.checks ?? [];
  const at = readingsAt(incident);
  const until = incident.end_ts_ms ?? now;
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
            <PlantProcess plant={incident.plant} tag={tag} onOpenDiagram={onOpenDiagram} /> · since{' '}
            <time dateTime={new Date(incident.start_ts_ms).toISOString()}>
              {time.moment(incident.start_ts_ms, now)}
            </time>
            {time.whose ? `, ${time.whose}` : ''}
            {until === null
              ? ''
              : ` (${incident.end_reason === undefined ? '' : 'lasted '}${formatDuration(until - incident.start_ts_ms)})`}
          </p>
          <p className={styles.meta}>
            {states(incident)}
            {incident.verdict
              ? ` · ${verdicts[incident.verdict]}, says ${incident.verdict_by ?? 'an operator'}`
              : ''}
          </p>
        </div>
        {actions}
      </header>
      {warning}
      <div className={styles.body}>
        <section>
          <h3 className={styles.heading}>What happened</h3>
          {at !== null && checks.length > 0 ? <FailedChecks checks={checks} at={at} tags={tags} /> : null}
          <p className={styles.prose}>{whatHappened(incident, now)}</p>
        </section>
        <section>
          <h3 className={styles.heading}>Where</h3>
          {at !== null && readings.length > 0 ? (
            <TagReadings readings={readings} checks={checks} at={at} tags={tags} onOpen={onOpenTag} />
          ) : (
            <Message>The detector had no score at that second, so no tag stands out.</Message>
          )}
        </section>
        <section>
          <h3 className={styles.heading} ref={trendRef} tabIndex={-1}>
            Trend
          </h3>
          <PaneBoundary name="The trend">
            <Trend incident={incident} tags={tags} endedAt={endedAt} />
          </PaneBoundary>
        </section>
        <section>
          <h3 className={styles.heading}>History</h3>
          <History id={incident.id} now={now} />
        </section>
      </div>
    </section>
  );
}
