import { useQuery } from '@tanstack/react-query';
import { useMemo } from 'react';
import { resolvedQuery } from '@/api/incidents';
import type { components } from '@/gen/alerts-api';

type Incident = components['schemas']['Incident'];

/** The plant's alarms this tag stood out in, newest first: those still open to someone, then the resolved ones. */
export function useTagAlarms(plant: string, tag: string, active: readonly Incident[] | undefined) {
  const resolved = useQuery(resolvedQuery(plant));
  const list = useMemo(
    () =>
      [...(active ?? []).filter((i) => i.plant === plant), ...(resolved.data?.incidents ?? [])]
        .filter((i) => i.evidence?.top_tags?.some((top) => top.tag === tag))
        .sort((a, b) => b.start_ts_ms - a.start_ts_ms),
    [active, resolved.data, plant, tag],
  );
  return {
    list,
    loading: active === undefined || resolved.isPending,
    error: resolved.error,
    /** Older resolved alarms exist than the ones looked through. */
    more: resolved.data?.more ?? false,
    retry: () => resolved.refetch(),
  };
}
