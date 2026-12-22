import type { components } from '@/gen/alerts-api';
import { deviation, normalBand } from './describe';
import { formatValue } from './format';
import type { PlantTime } from './time';

type Schemas = components['schemas'];
type Incident = Schemas['Incident'];
type History = Schemas['PlantHistory'];

const MINUTE = 60_000;
/** Long enough to see what normal looked like, and to see it come back. */
const BEFORE_MS = 10 * MINUTE;
const AFTER_MS = 5 * MINUTE;
/** With the score, as many strips as fit beside each other's readings without scrolling between them. */
const MAX_TAGS = 3;

/** A stretch of plant time, in ms. */
export type Span = { from: number; to: number };
type Band = { low: number; high: number };
export type Strip = {
  /** The tag's name, or "Score". */
  name: string;
  meaning: string;
  unit: string;
  min: readonly (number | null)[];
  max: readonly (number | null)[];
  /** Where a tag normally is. */
  band?: Band;
  /** What the score has to pass to raise an alarm. */
  line?: number;
};

/** The stretch of plant time worth drawing around an alarm; `to` is null while the alarm lasts: up to now. */
export const trendRange = ({ start_ts_ms, end_ts_ms }: Incident): { from: number; to: number | null } => ({
  from: start_ts_ms - BEFORE_MS,
  to: end_ts_ms === undefined ? null : end_ts_ms + AFTER_MS,
});

export const trendTags = ({ evidence }: Incident): string[] =>
  (evidence?.top_tags ?? []).slice(0, MAX_TAGS).map(({ tag }) => tag);

/** One strip for the plant's score, then one per tag. */
export function trendStrips(
  history: History,
  { evidence }: Incident,
  tags: ReadonlyMap<string, Schemas['Tag']> | undefined,
): Strip[] {
  const score: Strip = {
    name: 'Score',
    meaning: `Alarm line ${formatValue(history.line)}`,
    unit: '',
    line: history.line,
    ...history.score,
  };
  return [
    score,
    ...history.tags.map(({ tag, min, max }): Strip => {
      const known = tags?.get(tag);
      const reading = evidence?.top_tags?.find((t) => t.tag === tag);
      const normal = reading ? deviation(reading) : null;
      return {
        name: tag,
        meaning: known?.description ?? 'No description',
        unit: known?.unit ? ` ${known.unit}` : '',
        min,
        max,
        ...(normal ? { band: { low: normal.low, high: normal.high } } : {}),
      };
    }),
  ];
}

/** One tag's strip, against what it read in training. */
export function tagStrip(
  tag: string,
  known: Schemas['Tag'] | undefined,
  { min, max }: Schemas['Extremes'],
): Strip {
  const band = normalBand(known?.normal_mean, known?.normal_std);
  return {
    name: tag,
    meaning: known?.description ?? 'No description',
    unit: known?.unit ? ` ${known.unit}` : '',
    min,
    max,
    ...(band ? { band } : {}),
  };
}

/** What a strip read at step `at`: one value, or the lowest and highest of the step; null where there is a gap. */
export function readingAt({ min, max, unit }: Strip, at: number): string | null {
  const [low, high] = [min[at] ?? null, max[at] ?? null];
  if (low === null || high === null) return null;
  const [from, to] = [formatValue(low), formatValue(high)];
  return from === to ? `${from}${unit}` : `${from} to ${to}${unit}`;
}

/** The last step that holds a reading, or -1. */
export const lastReading = ({ max }: Strip): number => max.findLastIndex((value) => value !== null);

const known = (values: Strip['min']): number[] => values.filter((v) => v !== null);

/** The values worth a label, most telling first: normal's edges or the alarm line, then readings beyond them. */
function marksOf({ min, max, band, line }: Strip): number[] {
  const [lows, highs] = [known(min), known(max)];
  const normal = band ? [band.high, band.low] : line === undefined ? [] : [line, 0];
  const beyond = lows.length > 0 ? [Math.max(...highs), Math.min(...lows)] : [];
  return [
    ...normal,
    ...beyond.filter((v) => normal.length === 0 || v > Math.max(...normal) || v < Math.min(...normal)),
  ];
}

/** The strip's scale: every mark, with room for half a label above and below. */
export function scaleOf(strip: Strip): [number, number] {
  const marks = marksOf(strip);
  if (marks.length === 0) return [0, 1];
  const [low, high] = [Math.min(...marks), Math.max(...marks)];
  const air = (high - low || Math.abs(high) || 1) * 0.16;
  return [low - air, high + air];
}

/** The marks that fit when a label takes `share` of the scale's height. Where two would touch, the first wins. */
export function labelledMarks(strip: Strip, [low, high]: readonly [number, number], share: number): number[] {
  const kept: number[] = [];
  for (const mark of marksOf(strip)) {
    if (kept.every((other) => Math.abs(other - mark) >= (high - low) * share)) kept.push(mark);
  }
  return kept.sort((a, b) => a - b);
}

/** Readings with a gap on both sides: there is no line to draw through them. */
export function isolated({ max }: Strip): number[] {
  const missing = (i: number) => (max[i] ?? null) === null;
  return max.flatMap((_, i) => (!missing(i) && missing(i - 1) && missing(i + 1) ? [i] : []));
}

/** The strip and its alarms in a few sentences, for whoever cannot see them. */
export function describeStrip(
  strip: Strip,
  times: readonly number[],
  alarms: readonly Pick<Incident, 'start_ts_ms' | 'end_ts_ms'>[],
  time: PlantTime,
): string {
  const first = strip.max.findIndex((value) => value !== null);
  const last = lastReading(strip);
  const [from, to] = [times[first], times[last]];
  if (from === undefined || to === undefined) return `${strip.name}: no readings.`;
  const [low, high] = [Math.min(...known(strip.min)), Math.max(...known(strip.max))].map(formatValue);
  const normal = strip.band
    ? ` Normal ${formatValue(strip.band.low)} to ${formatValue(strip.band.high)}${strip.unit}.`
    : ` ${strip.meaning}.`;
  const during = alarms.map(({ start_ts_ms, end_ts_ms }) =>
    end_ts_ms === undefined
      ? `since ${time.clock(start_ts_ms)}`
      : `from ${time.clock(start_ts_ms)} to ${time.clock(end_ts_ms)}`,
  );
  return (
    `${strip.name} went from ${readingAt(strip, first)} at ${time.clock(from)} to ${readingAt(strip, last)} at ` +
    `${time.clock(to)}, lowest ${low}, highest ${high}${strip.unit}.${normal}` +
    (during.length > 0 ? ` In alarm ${during.join(', ')}.` : '')
  );
}
