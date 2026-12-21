import { TIME_ZONE } from './recorded';

const SECOND = 1000;
const MINUTE = 60 * SECOND;
const HOUR = 60 * MINUTE;
const DAY = 24 * HOUR;

/** "just now", "42 s ago", "4 min ago", "3 h ago", "2 d ago". Negative ages (clock skew) read as "just now". */
export function formatAgo(ageMs: number): string {
  if (ageMs < SECOND) return 'just now';
  if (ageMs < MINUTE) return `${Math.floor(ageMs / SECOND)} s ago`;
  if (ageMs < HOUR) return `${Math.floor(ageMs / MINUTE)} min ago`;
  if (ageMs < DAY) return `${Math.floor(ageMs / HOUR)} h ago`;
  return `${Math.floor(ageMs / DAY)} d ago`;
}

/** "94 s", "4 min", "2 h 5 min". */
export function formatDuration(ms: number): string {
  if (ms < 2 * MINUTE) return `${Math.max(0, Math.round(ms / SECOND))} s`;
  if (ms < HOUR) return `${Math.floor(ms / MINUTE)} min`;
  const minutes = Math.floor((ms % HOUR) / MINUTE);
  return `${Math.floor(ms / HOUR)} h${minutes > 0 ? ` ${minutes} min` : ''}`;
}

const zone = TIME_ZONE ? { timeZone: TIME_ZONE } : {};
const clock = new Intl.DateTimeFormat('en-GB', {
  hour: '2-digit',
  minute: '2-digit',
  second: '2-digit',
  ...zone,
});
const day = new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short', year: 'numeric', ...zone });

/** 24-hour plant time with seconds: "13:21:42". */
export const formatClock = (ts: number): string => clock.format(ts);

/** The clock time, with the date in front when `ts` is not on the same day as `reference`. */
export const formatMoment = (ts: number, reference: number | null): string =>
  reference !== null && day.format(ts) === day.format(reference) ? formatClock(ts) : formatDateTime(ts);

/** "13 Sept 2020, 13:21:42". */
export const formatDateTime = (ts: number): string => `${day.format(ts)}, ${clock.format(ts)}`;
