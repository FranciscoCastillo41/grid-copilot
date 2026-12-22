import { useMemo, useState } from 'react';
import type { components } from '@/gen/alerts-api';
import { alarmKey } from '@/lib/incidents';
import { formatClock } from '@/lib/time';
import { describeStrip, lastReading, readingAt, trendRange, trendStrips } from '@/lib/trend';
import { StaleBanner } from '@/ui/StaleBanner';
import { TrendStrip } from '@/ui/TrendStrip';
import { AlarmSpan } from './AlarmSpan';
import { TimePointer } from './TimePointer';
import styles from './TrendStrips.module.css';

type Schemas = components['schemas'];
type Props = {
  history: Schemas['PlantHistory'];
  /** When its first step begins. */
  start: number;
  incident: Schemas['Incident'];
  tags: ReadonlyMap<string, Schemas['Tag']> | undefined;
  /** The last request for newer readings failed. */
  outdated: boolean;
};

/** The strips of one alarm, on one time axis. Pointing at a second shows every reading at that second. */
export function TrendStrips({ history, start, incident, tags, outdated }: Props) {
  const [chosen, setChosen] = useState<number | null>(null);
  const strips = useMemo(() => trendStrips(history, incident, tags), [history, incident, tags]);
  const stepMs = history.step_s * 1000;
  const times = useMemo(() => history.score.min.map((_, i) => start + i * stepMs), [history, start, stepMs]);
  const newest = history.newest_ts_ms ?? start;
  const { from, to } = trendRange(incident);
  const range = { from, to: Math.min(to ?? newest, newest) };
  const shaded = { from: incident.start_ts_ms, to: incident.end_ts_ms ?? range.to };
  // The choice is a moment, not a step: the next answer may hold longer steps, or start later.
  const step = chosen === null ? -1 : Math.floor((chosen - start) / stepMs);
  const pointed = step in times ? step : null;
  const oldest = history.oldest_ts_ms ?? start;
  return (
    <div className={styles.strips}>
      {outdated ? (
        <StaleBanner
          what="The trend is not updating"
          detail={`Readings stop at ${formatClock(range.to)}. Trying again.`}
        />
      ) : null}
      {strips.map((strip, i) => {
        const last = lastReading(strip);
        const reading = readingAt(strip, pointed ?? last);
        const readAt = times[last];
        // One step is a frame on its way; more is a sensor that has gone quiet.
        const old = pointed === null && readAt !== undefined && last < times.length - 2;
        return (
          <div key={strip.name}>
            <p className={styles.label}>
              <span className={strip.line === undefined ? styles.tag : undefined}>{strip.name}</span>
              <span className={styles.meaning}>{strip.meaning}</span>
              <span className={styles.value}>
                {reading ?? 'No reading'}
                {old ? ` at ${formatClock(readAt)}` : ''}
              </span>
            </p>
            <TrendStrip
              strip={strip}
              times={times}
              range={range}
              shaded={shaded}
              label={describeStrip(strip, times, incident)}
              showTimes={i === strips.length - 1}
              pointed={pointed}
              onPoint={setChosen}
            />
          </div>
        );
      })}
      <AlarmSpan
        alarm={alarmKey(incident.severity)}
        cleared={incident.end_reason !== undefined}
        range={range}
        span={shaded}
      />
      <TimePointer strips={strips} times={times} pointed={pointed} onPoint={setChosen}>
        Readings to {formatClock(range.to)}.
        {oldest > from ? ` None are kept from before ${formatClock(oldest)}.` : ''}
      </TimePointer>
    </div>
  );
}
