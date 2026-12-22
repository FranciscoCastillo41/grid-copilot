import { type UseQueryResult, useQuery } from '@tanstack/react-query';
import { type ReactNode, type Ref, useEffect, useRef } from 'react';
import { tagsQuery } from '@/api/plants';
import type { components } from '@/gen/alerts-api';
import type { Silence } from '@/lib/freshness';
import { processName } from '@/lib/incidents';
import { shortcuts } from '@/lib/shortcuts';
import type { TagWindow } from '@/lib/tagWindow';
import { formatDateTime } from '@/lib/time';
import { Button } from '@/ui/Button';
import { Failure } from '@/ui/Failure';
import { Message } from '@/ui/Message';
import { SilenceBanner } from '@/ui/SilenceBanner';
import { Skeleton } from '@/ui/Skeleton';
import { Readings } from './Readings';
import { TagAlarms } from './TagAlarms';
import { TagTrend, type TrendMover } from './TagTrend';
import styles from './TagView.module.css';
import { useTagAlarms } from './useTagAlarms';

type Schemas = components['schemas'];
type Props = {
  plant: string;
  tag: string;
  plants: UseQueryResult<Schemas['Plant'][]>;
  /** Alarms not resolved yet; undefined until they have been read. */
  incidents: readonly Schemas['Incident'][] | undefined;
  /** The plant's own time, or null before its first frame. */
  clock: number | null;
  silence: Silence | null;
  window: TagWindow;
  mover: Ref<TrendMover>;
  /** Where closing leads. */
  back: string;
  onWindow: (window: TagWindow) => void;
  onSelect: (id: string) => void;
  onClose: () => void;
};

/** One tag on its own: a long trend, its alarms, and its readings second by second (DESIGN.md 4.1, level 4). */
export function TagView(props: Props) {
  const { plant, tag, plants, incidents, clock, silence, window, mover, back } = props;
  const heading = useRef<HTMLHeadingElement>(null);
  const own = plants.data?.find(({ id }) => id === plant);
  const tags = useQuery({ ...tagsQuery(plant), enabled: own !== undefined });
  const known = tags.data?.get(tag);
  const ended = own?.state === 'done';
  const alarms = useTagAlarms(plant, tag, incidents);

  useEffect(() => {
    const opener = document.activeElement;
    heading.current?.focus();
    return () => {
      // Back to what opened it, unless the operator has already gone somewhere else.
      if (document.activeElement === document.body && opener instanceof HTMLElement) {
        opener.focus({ preventScroll: true });
      }
    };
  }, []);

  const body = (): ReactNode => {
    if (plants.isPending) return <Skeleton rows={6} label="Loading plants" />;
    if (!plants.data) {
      return (
        <Failure title="Plants could not be loaded" error={plants.error} onRetry={() => plants.refetch()} />
      );
    }
    if (!own) {
      return <Message>The alert service is watching no plant called {plant}.</Message>;
    }
    if (tags.data && !known) {
      return (
        <Message>
          {plant} sends no tag called {tag}.
        </Message>
      );
    }
    return (
      <>
        {tags.error ? (
          <Failure
            title="What this tag measures could not be loaded"
            error={tags.error}
            onRetry={() => tags.refetch()}
          />
        ) : null}
        <TagTrend
          ref={mover}
          data={ended ? 'ended' : silence ? 'stopped' : 'arriving'}
          plant={plant}
          tag={tag}
          known={known}
          clock={clock}
          window={window}
          alarms={alarms.list}
          onWindow={props.onWindow}
        />
        <div className={styles.columns}>
          <TagAlarms
            tag={tag}
            alarms={alarms}
            now={silence || ended ? null : clock}
            onSelect={props.onSelect}
          />
          <Readings plant={plant} tag={tag} known={known} until={window.until} ended={ended} />
        </div>
      </>
    );
  };

  return (
    <section className={styles.view} aria-label="Tag">
      <header className={styles.header}>
        <div className={styles.titles}>
          <h2 className={styles.title} ref={heading} tabIndex={-1}>
            <span className={styles.tag}>{tag}</span> {known?.description}
          </h2>
          <p className={styles.meta}>
            {plant} · {processName(tag)}
            {ended && clock !== null ? ` · data ended ${formatDateTime(clock)}` : ''}
            {known && !known.used_by_model ? ' · not used by the detector' : ''}
          </p>
        </div>
        <Button shortcut={shortcuts.close.keys} onClick={props.onClose}>
          {back}
        </Button>
      </header>
      {silence ? <SilenceBanner silence={silence} plant={plant} what="This tag" /> : null}
      <div className={styles.body}>{body()}</div>
    </section>
  );
}
