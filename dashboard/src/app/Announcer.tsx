import type { components } from '@/gen/alerts-api';
import { processName, topTag } from '@/lib/incidents';

type Incident = components['schemas']['Incident'];
type Props = { incidents: readonly Incident[] };

const latest = (incidents: readonly Incident[], severity: Incident['severity']) =>
  incidents
    .filter((i) => i.severity === severity)
    .reduce<Incident | null>((a, b) => (a && a.opened_ts_ms >= b.opened_ts_ms ? a : b), null);

const sentence = (incident: Incident | null) =>
  incident
    ? `${incident.severity} alarm: ${processName(topTag(incident))}, ${topTag(incident)}, ${incident.plant}`
    : '';

/** Reads each new alarm to a screen reader: high ones interrupt, low ones wait. Acknowledging says nothing. */
export function Announcer({ incidents }: Props) {
  return (
    <div className="visually-hidden">
      <p aria-live="assertive">{sentence(latest(incidents, 'high'))}</p>
      <p aria-live="polite">{sentence(latest(incidents, 'low'))}</p>
    </div>
  );
}
