import { queryOptions, type UseQueryResult, useQuery } from '@tanstack/react-query';
import { type ReactNode, useMemo } from 'react';
import { currentQuery, tagsQuery } from '@/api/plants';
import type { components } from '@/gen/alerts-api';
import type { Silence } from '@/lib/freshness';
import { type AlarmKey, alarmKey, PROCESSES, type ProcessKey, processOf, topTag } from '@/lib/incidents';
import { ChartFailure } from '@/ui/ChartFailure';
import { DetailPane } from '@/ui/DetailPane';
import { Failure } from '@/ui/Failure';
import { Message } from '@/ui/Message';
import { usePlantTime } from '@/ui/plantTime';
import { Segments } from '@/ui/Segments';
import { SilenceBanner } from '@/ui/SilenceBanner';
import { Skeleton } from '@/ui/Skeleton';
import { StaleBanner } from '@/ui/StaleBanner';

type Schemas = components['schemas'];
type Props = {
  plant: string;
  process: ProcessKey;
  plants: UseQueryResult<Schemas['Plant'][]>;
  /** Alarms not resolved yet; undefined until they have been read. */
  incidents: readonly Schemas['Incident'][] | undefined;
  /** The plant's own time, or null before its first frame. */
  clock: number | null;
  silence: Silence | null;
  back: string;
  onProcess: (process: ProcessKey) => void;
  onOpenTag: (tag: string) => void;
  onClose: () => void;
};

const bodyQuery = queryOptions({
  queryKey: ['process-body'],
  queryFn: () => import('./ProcessBody'),
  staleTime: Number.POSITIVE_INFINITY,
});

/** One process of a plant, with what every instrument reads now (DESIGN.md 4.1, level 2 and 3). */
export function ProcessView(props: Props) {
  const time = usePlantTime();
  const { plant, process, plants, incidents, clock, silence, back } = props;
  const own = plants.data?.find(({ id }) => id === plant);
  const tags = useQuery({ ...tagsQuery(plant), enabled: own !== undefined });
  const mine = useMemo(
    () => [...(tags.data?.values() ?? [])].filter(({ tag }) => processOf(tag) === process),
    [tags.data, process],
  );
  const names = useMemo(() => mine.map(({ tag }) => tag), [mine]);
  const drawing = useQuery(bodyQuery);
  const ended = own?.state === 'done';
  const current = useQuery({
    ...currentQuery(plant, names, clock, ended),
    enabled: names.length > 0,
  });
  /** The worst alarm still going that each tag leads. */
  const alarms = useMemo(() => {
    const going = (incidents ?? []).filter((i) => i.plant === plant && i.end_reason === undefined);
    const worstLast = going.toSorted((a, b) => alarmKey(b.severity).localeCompare(alarmKey(a.severity)));
    return new Map(worstLast.map((i): [string, AlarmKey] => [topTag(i) ?? '', alarmKey(i.severity)]));
  }, [incidents, plant]);

  // As tall as the diagram is, so that nothing moves when it comes.
  const rows = process === 'P1' ? 16 : 6;

  const body = (): ReactNode => {
    if (plants.isPending || (own && tags.isPending))
      return <Skeleton rows={rows} label="Loading instruments" />;
    if (!plants.data) {
      return (
        <Failure title="Plants could not be loaded" error={plants.error} onRetry={() => plants.refetch()} />
      );
    }
    if (!own) return <Message>The alert service is watching no plant called {plant}.</Message>;
    if (!tags.data) {
      return (
        <Failure
          title="The instruments could not be loaded"
          error={tags.error}
          onRetry={() => tags.refetch()}
        />
      );
    }
    if (mine.length === 0) return <Message>This plant sends nothing from this process.</Message>;
    if (drawing.error) return <ChartFailure what="diagram" error={drawing.error} />;
    if (!current.data) {
      return current.error ? (
        <Failure
          title="The readings could not be loaded"
          error={current.error}
          onRetry={() => current.refetch()}
        />
      ) : (
        <Skeleton rows={rows} label="Loading readings" />
      );
    }
    if (!drawing.data) return <Skeleton rows={rows} label="Loading diagram" />;
    const { newest, readings } = current.data;
    if (newest === null) {
      return (
        <Message>
          The service holds no readings for this plant yet. They start again after each restart.
        </Message>
      );
    }
    const { ProcessBody } = drawing.data;
    return (
      <>
        {current.error || current.failureCount > 1 ? (
          <StaleBanner
            what="These readings are not updating"
            detail={`They were taken at ${time.clock(newest)}. Trying again.`}
          />
        ) : null}
        {incidents === undefined ? (
          <StaleBanner what="Alarms are not known" detail="None can be marked here until they are read." />
        ) : null}
        <ProcessBody
          process={process}
          tags={mine}
          readings={readings}
          alarms={alarms}
          onOpen={props.onOpenTag}
        />
      </>
    );
  };

  const taken = current.data?.newest ?? null;
  return (
    <DetailPane
      label="Plant diagram"
      title={`${plant} ${PROCESSES[process]}`}
      meta={
        taken === null
          ? 'What every instrument reads'
          : `${ended ? 'Data ended. Last readings' : 'Readings'} at ${ended ? time.dateTime(taken) : time.clock(taken)}${time.whose ? `, ${time.whose}` : ''}`
      }
      warning={silence ? <SilenceBanner silence={silence} plant={plant} what="This diagram" /> : null}
      back={back}
      onClose={props.onClose}
    >
      <Segments
        legend="Process"
        options={(Object.keys(PROCESSES) as ProcessKey[]).map((key) => ({ key, label: PROCESSES[key] }))}
        chosen={process}
        onChoose={props.onProcess}
      />
      {body()}
    </DetailPane>
  );
}
