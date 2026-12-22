import { useEffect, useRef } from 'react';
import type { components } from '@/gen/alerts-api';
import { processName, topTag } from '@/lib/incidents';
import type { PlantTime } from '@/lib/time';

type Incident = components['schemas']['Incident'];
type Props = {
  /** Undefined until the list has been read. */
  incidents: readonly Incident[] | undefined;
  /** How a plant's times are written. */
  times: (plant: string) => PlantTime;
};

/** Changes when an alarm starts, comes back or becomes more serious; not when somebody acts on it. */
const occurrence = ({ reopens, severity }: Incident) => `${reopens} ${severity}`;

const sentence = (incident: Incident, time: PlantTime) =>
  `${incident.severity} alarm${incident.reopens > 0 ? `, back again (${incident.reopens})` : ''}: ${processName(topTag(incident))}, ${topTag(incident) ?? 'no tag'}, ${incident.plant}, ${time.clock(incident.opened_ts_ms)}${time.whose ? `, ${time.whose}` : ''}.`;

/** Reads each new alarm to a screen reader: high ones interrupt, low ones wait. Acknowledging says nothing. */
export function Announcer({ incidents, times }: Props) {
  const heard = useRef<Map<string, string> | null>(null);
  const high = useRef<HTMLParagraphElement>(null);
  const low = useRef<HTMLParagraphElement>(null);

  useEffect(() => {
    if (!incidents || !high.current || !low.current) return;
    const going = incidents.filter((i) => i.end_reason === undefined);
    const before = heard.current;
    heard.current = new Map(incidents.map((i) => [i.id, occurrence(i)]));
    if (before === null) {
      low.current.textContent = `${going.length} ${going.length === 1 ? 'alarm' : 'alarms'} going on.`;
      return;
    }
    const fresh = going.filter((i) => before.get(i.id) !== occurrence(i));
    for (const [region, severity] of [
      [high.current, 'high'],
      [low.current, 'low'],
    ] as const) {
      const said = fresh.filter((i) => i.severity === severity).map((i) => sentence(i, times(i.plant)));
      if (said.length > 0) region.textContent = said.join(' ');
    }
  }, [incidents, times]);

  return (
    <div className="visually-hidden">
      <p ref={high} aria-live="assertive" />
      <p ref={low} aria-live="polite" />
    </div>
  );
}
