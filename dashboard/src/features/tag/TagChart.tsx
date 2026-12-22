import { useMemo, useState } from 'react';
import type { components } from '@/gen/alerts-api';
import { density } from '@/gen/tokens';
import { alarmSpan } from '@/lib/incidents';
import { moveView, type TagWindow, viewOf } from '@/lib/tagWindow';
import { describeStrip, lastReading, tagStrip } from '@/lib/trend';
import { AlarmSpans } from '@/ui/AlarmSpans';
import { usePlantTime } from '@/ui/plantTime';
import { TimePointer } from '@/ui/TimePointer';
import { TrendStrip } from '@/ui/TrendStrip';
import { CurrentReading } from './CurrentReading';
import styles from './TagChart.module.css';
import { useDrag } from './useDrag';

type Schemas = components['schemas'];
type Props = {
  tag: string;
  known: Schemas['Tag'] | undefined;
  history: Schemas['PlantHistory'];
  /** What it holds: the first step of the answer, and the ends of what the service keeps. */
  held: { start: number; oldest: number; newest: number };
  window: TagWindow;
  /** The alarms this tag stood out in. */
  alarms: readonly Schemas['Incident'][];
  /** Whether another stretch of time is on its way. */
  waiting: boolean;
  data: 'arriving' | 'stopped' | 'ended';
  onWindow: (window: TagWindow) => void;
};

/** The trend of one tag over the time chosen. Dragging it looks earlier or later. */
export function TagChart(props: Props) {
  const time = usePlantTime();
  const { tag, known, history, held, window, alarms, waiting, data, onWindow } = props;
  const [chosen, setChosen] = useState<number | null>(null);
  const { start, oldest, newest } = held;
  const settled = viewOf(window, newest);
  const { offset, handlers } = useDrag({
    place: window.until,
    // What one pixel across the plot is worth.
    msPerPixel: (width) => (settled.to - settled.from) / (width - density['chart.axis']),
    onDrop: (by) => {
      const until = moveView(settled, by, held);
      if (until !== window.until) onWindow({ ...window, until });
      return until !== window.until;
    },
  });
  const view = offset === 0 ? settled : viewOf({ ...window, until: moveView(settled, offset, held) }, newest);

  const stepMs = history.step_s * 1000;
  const extremes = history.tags[0];
  const { strip, times } = useMemo(() => {
    const { min = [], max = [] } = extremes ?? {};
    // Only what is on screen: it sets the scale and what the summary says.
    const first = Math.max(0, Math.floor((view.from - start) / stepMs));
    const end = Math.max(first, Math.floor((view.to - start) / stepMs) + 1);
    const shown = { min: min.slice(first, end), max: max.slice(first, end) };
    return {
      strip: tagStrip(tag, known, shown),
      times: shown.min.map((_, i) => start + (first + i) * stepMs),
    };
  }, [extremes, tag, known, view.from, view.to, start, stepMs]);
  const inView = useMemo(
    () =>
      alarms.filter(
        (i) => i.start_ts_ms <= view.to && (i.end_ts_ms ?? Number.POSITIVE_INFINITY) >= view.from,
      ),
    [alarms, view.from, view.to],
  );
  const shaded = useMemo(() => inView.map((i) => alarmSpan(i, newest)), [inView, newest]);

  // The choice is a moment, not a step: it stays put when the steps get longer or the view moves.
  const step = chosen === null ? -1 : Math.floor((chosen - (times[0] ?? 0)) / stepMs);
  const pointed = step in times ? step : null;
  const shownStep = pointed ?? lastReading(strip);
  const latest = data === 'arriving' ? 'Following the newest reading.' : 'The last readings.';
  const said = waiting ? 'Loading readings.' : view.to < newest ? 'Looking back.' : latest;
  return (
    <>
      <CurrentReading strip={strip} known={known} step={shownStep} at={times[shownStep]} />
      <div>
        <div className={styles.plot} {...handlers}>
          <TrendStrip
            tall
            showTimes
            strip={strip}
            times={times}
            range={view}
            shaded={shaded}
            label={describeStrip(strip, times, inView, time)}
            pointed={pointed}
            onPoint={setChosen}
          />
        </div>
        <AlarmSpans alarms={shaded} range={view} />
        <TimePointer strips={[strip]} times={times} pointed={pointed} onPoint={setChosen}>
          {said} {time.moment(view.from, newest)} to {time.moment(view.to, view.from)}.
          {oldest > view.from ? ` None are kept from before ${time.clock(oldest)}.` : ''}
        </TimePointer>
      </div>
    </>
  );
}
