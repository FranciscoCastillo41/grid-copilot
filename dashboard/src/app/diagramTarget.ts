import type { components } from '@/gen/alerts-api';
import { type ProcessKey, processOf, topTag } from '@/lib/incidents';
import type { usePlace } from './usePlace';

type Options = {
  place: Pick<ReturnType<typeof usePlace>, 'selected' | 'tag' | 'diagram'>;
  incident: components['schemas']['Incident'] | undefined;
  firstPlant: string | undefined;
};

/** Where D leads: the process of what is in front, or the first plant when nothing is. Null when there is none. */
export function diagramTarget({ place, incident, firstPlant }: Options) {
  const at = (plant: string, process: ProcessKey | null) => (process ? { plant, process } : null);
  if (place.tag) return at(place.tag.plant, processOf(place.tag.name));
  if (place.diagram) return null;
  if (place.selected !== null) return incident ? at(incident.plant, processOf(topTag(incident))) : null;
  return firstPlant === undefined ? null : at(firstPlant, 'P1');
}
