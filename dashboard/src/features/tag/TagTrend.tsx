import { useQuery } from '@tanstack/react-query';
import { type Ref, useEffect, useImperativeHandle, useState } from 'react';
import { tagHistoryQuery } from '@/api/plants';
import type { components } from '@/gen/alerts-api';
import { whenIdle } from '@/lib/idle';
import { covers, moveView, type TagWindow, viewOf } from '@/lib/tagWindow';
import { TagPlot } from './TagPlot';
import { WindowControls } from './WindowControls';

type Schemas = components['schemas'];
/** Moves the trend half a screen; for the keymap. */
export type TrendMover = { move: (direction: 1 | -1) => void };
type Props = {
  plant: string;
  tag: string;
  known: Schemas['Tag'] | undefined;
  /** The plant's own time, or null before its first frame. */
  clock: number | null;
  /** Whether the plant's data is arriving, has stopped, or has come to its end. */
  data: 'arriving' | 'stopped' | 'ended';
  window: TagWindow;
  alarms: readonly Schemas['Incident'][];
  onWindow: (window: TagWindow) => void;
  ref: Ref<TrendMover>;
};

/** The trend of one tag and the buttons that choose its time, which stay whatever happens to the trend. */
export function TagTrend({ plant, tag, known, clock, data, window, alarms, onWindow, ref }: Props) {
  // The tag's name shows first: the key that opened it must not wait for a chart.
  const [enabled, setEnabled] = useState(false);
  useEffect(() => whenIdle(() => setEnabled(true)), []);
  const readings = useQuery({
    ...tagHistoryQuery(plant, tag, window, clock),
    enabled,
    // Another stretch of time replaces what is drawn once it is there.
    placeholderData: (last) => last,
    ...(data === 'ended' ? { refetchInterval: false } : {}),
  });
  const { oldest_ts_ms: oldest = null, newest_ts_ms = null } = readings.data?.history ?? {};
  // A window in the past stops asking once it is complete, while the plant goes on.
  const newest = window.until === null ? newest_ts_ms : newest_ts_ms && Math.max(newest_ts_ms, clock ?? 0);
  const held = oldest === null || newest === null ? null : { oldest, newest };
  const move = (direction: 1 | -1) => {
    if (!held) return;
    const view = viewOf(window, held.newest);
    const until = moveView(view, (direction * (view.to - view.from)) / 2, held);
    if (until !== window.until) onWindow({ ...window, until });
  };
  useImperativeHandle(ref, () => ({ move }));

  // The last answer stays up while the next is on its way, but never passes for a time it does not hold.
  const waiting =
    readings.isPlaceholderData && readings.data !== undefined && !covers(readings.data.history, window);
  return (
    <>
      <WindowControls
        span={window.span}
        latest={window.until === null}
        hasEarlier={held !== null && viewOf(window, held.newest).from > held.oldest}
        onSpan={(span) => onWindow({ ...window, span })}
        onMove={move}
        onLatest={() => onWindow({ ...window, until: null })}
      />
      <TagPlot
        tag={tag}
        known={known}
        readings={readings}
        enabled={enabled}
        held={held}
        window={waiting && readings.data ? readings.data.window : window}
        waiting={waiting}
        data={data}
        alarms={alarms}
        onWindow={onWindow}
      />
    </>
  );
}
