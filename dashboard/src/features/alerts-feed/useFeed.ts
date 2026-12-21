import { useQueries, useQuery } from '@tanstack/react-query';
import { useMemo } from 'react';
import { activeIncidentsQuery } from '@/api/incidents';
import { plantsQuery, tagsQuery } from '@/api/plants';
import type { components } from '@/gen/alerts-api';
import { buildFeed, isBurst, matchesFilter, recentCount, type SectionKey } from '@/lib/feed';
import { plantFreshness } from '@/lib/freshness';
import { plantClocks } from '@/lib/incidents';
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
  const incidents = active.data?.incidents;
  const staleIds = useNowSelect((now) =>
    (plants.data ?? [])
      .filter((plant) => plantFreshness(plant, plants.dataUpdatedAt, now).kind === 'stale')
      .map((plant) => plant.id)
      .join('\n'),
  );
  const stalePlants = useMemo<ReadonlySet<string>>(() => new Set(staleIds.split('\n')), [staleIds]);
  const clocks = useMemo(() => plantClocks(plants.data ?? []), [plants.data]);
  const recent = useMemo(() => recentCount(incidents ?? [], clocks), [incidents, clocks]);
  const burst = isBurst(recent);
  const shown = useMemo(() => {
    const words = filter.trim();
    return (incidents ?? []).filter(
      (i) =>
        (view === null || i.status === view) &&
        (plant === null || i.plant === plant) &&
        (words === '' || matchesFilter(i, words)),
    );
  }, [incidents, view, plant, filter]);
  const rows = useMemo(
    () => buildFeed(shown, { burst, expanded, selected }),
    [shown, burst, expanded, selected],
  );
  const countNew = (list: readonly Incident[]) => list.filter((i) => i.status === 'open').length;

  return {
    active,
    /** Undefined until the list has been read once: unknown is not the same as none. */
    incidents,
    moreCleared: active.data?.moreCleared ?? false,
    plants,
    stalePlants,
    clocks,
    tags,
    rows,
    hiddenNew: countNew(incidents ?? []) - countNew(shown),
    burst: burst ? recent : null,
  };
}
