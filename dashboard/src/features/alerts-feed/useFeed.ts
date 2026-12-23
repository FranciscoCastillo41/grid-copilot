import { useQueries, useQuery } from '@tanstack/react-query';
import { useMemo, useState } from 'react';
import { usePendingActions, withPending } from '@/api/actions';
import { activeIncidentsQuery, resolvedQuery } from '@/api/incidents';
import { plantsQuery, tagsQuery } from '@/api/plants';
import { streamQuery } from '@/api/stream';
import type { components } from '@/gen/alerts-api';
import { buildFeed, isBurst, matchesFilter, recentCount, type SectionKey } from '@/lib/feed';
import { plantFreshness } from '@/lib/freshness';
import { isActive, plantClocks } from '@/lib/incidents';
import { timeIn } from '@/lib/time';
import { useNowSelect } from '@/ui/useNow';

type Incident = components['schemas']['Incident'];
type Tag = components['schemas']['Tag'];

type Options = {
  view: SectionKey | null;
  plant: string | null;
  filter: string;
  selected: string | null;
  expanded: ReadonlySet<string>;
};

/** Everything the feed and its keyboard shortcuts share: rows in screen order, plant clocks, tag meanings. */
export function useFeed({ view, plant, filter, selected, expanded }: Options) {
  const active = useQuery(activeIncidentsQuery);
  const resolved = useQuery({ ...resolvedQuery(plant), enabled: view === 'resolved' });
  const source = view === 'resolved' ? resolved : active;
  const plants = useQuery(plantsQuery);
  const plantIds = plants.data?.map((plant) => plant.id) ?? [];
  const tags = useQueries({
    queries: plantIds.map(tagsQuery),
    combine: (results) =>
      new Map(
        results.flatMap((result, i): [string, ReadonlyMap<string, Tag>][] => {
          const id = plantIds[i];
          return result.data && id !== undefined ? [[id, result.data]] : [];
        }),
      ),
  });
  const pending = usePendingActions();
  const listed = active.data?.incidents;
  const incidents = useMemo(
    () => (pending.length === 0 ? listed : listed?.map((i) => withPending(i, pending)).filter(isActive)),
    [listed, pending],
  );
  const staleIds = useNowSelect((now) =>
    (plants.data ?? [])
      .filter((plant) => plantFreshness(plant, plants.dataUpdatedAt, now).kind === 'stale')
      .map((plant) => plant.id)
      .join('\n'),
  );
  const stalePlants = useMemo<ReadonlySet<string>>(() => new Set(staleIds.split('\n')), [staleIds]);
  const clocks = useMemo(() => plantClocks(plants.data ?? []), [plants.data]);
  /** How each plant's times are written; a plant not known yet has this console's. */
  const times = useMemo(() => {
    const zones = new Map((plants.data ?? []).map((plant) => [plant.id, plant.time_zone]));
    return (plant: string) => timeIn(zones.get(plant) ?? null);
  }, [plants.data]);
  const recent = useMemo(() => recentCount(incidents ?? [], clocks), [incidents, clocks]);
  const { data: stream } = useQuery(streamQuery);
  const down = stream?.kind === 'down';
  // The plants' clocks go on while the stream is down and the list stands still. A burst would seem to pass, and its
  // groups fall apart under the operator, so they stay until alarms arrive again.
  const [grouped, setGrouped] = useState(false);
  const burst = isBurst(recent) || (down && grouped);
  if (burst !== grouped) setGrouped(burst);
  const shown = useMemo(() => {
    const words = filter.trim();
    return ((view === 'resolved' ? resolved.data?.incidents : incidents) ?? []).filter(
      (i) =>
        (view === null || i.status === view) &&
        (plant === null || i.plant === plant) &&
        (words === '' || matchesFilter(i, words)),
    );
  }, [incidents, resolved.data?.incidents, view, plant, filter]);
  const rows = useMemo(
    () => buildFeed(shown, { burst: burst && view !== 'resolved', expanded, selected }),
    [shown, burst, view, expanded, selected],
  );
  const countNew = (list: readonly Incident[]) => list.filter((i) => i.status === 'open').length;

  return {
    /** The read behind the rows, for its loading and failed states. */
    source,
    /** The read behind every alarm not resolved yet, whatever the feed shows. */
    active,
    /** Undefined until the list has been read once: unknown is not the same as none. */
    incidents,
    /** Older resolved alarms exist than the ones listed. */
    moreResolved: view === 'resolved' && (resolved.data?.more ?? false),
    moreCleared: active.data?.moreCleared ?? false,
    plants,
    stalePlants,
    clocks,
    times,
    tags,
    rows,
    hiddenNew: countNew(incidents ?? []) - countNew(shown),
    /** How many alarms the burst has; null without one, and while nobody can know. */
    burst: burst && !down ? recent : null,
  };
}
