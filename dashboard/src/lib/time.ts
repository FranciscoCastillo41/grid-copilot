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

/** How a plant's times are written: in the zone where it stands, so a clock on site reads the same. */
export type PlantTime = {
  /** 24-hour time with seconds: "13:21:42". */
  clock: (ts: number) => string;
  /** "13 Sept 2020, 13:21:42". */
  dateTime: (ts: number) => string;
  /** The clock time, with the date in front when `ts` is not on the same day as `reference`. */
  moment: (ts: number, reference: number | null) => string;
  /** Whose time it is, for the screen: "Seoul time", or empty when this console is in the same zone. */
  whose: string;
  /** Whose time it is, for text read elsewhere: always said, as "GMT+09:00" when the zone has no name to give. */
  zoneAt: (ts: number) => string;
};

function formats(timeZone: string | undefined) {
  const zone = timeZone === undefined ? {} : { timeZone };
  const time = { hour: '2-digit', minute: '2-digit', second: '2-digit' } as const;
  return {
    clock: new Intl.DateTimeFormat('en-GB', { ...time, ...zone }),
    day: new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short', year: 'numeric', ...zone }),
    offset: new Intl.DateTimeFormat('en-GB', { timeZoneName: 'longOffset', ...zone }),
  };
}

function known(zone: string | null): string | null {
  try {
    if (zone !== null) formats(zone);
    return zone;
  } catch {
    // A zone this browser has never heard of.
    return null;
  }
}

function build(named: string | null): PlantTime {
  const zone = known(named);
  const { clock, day, offset } = formats(zone ?? undefined);
  // By name: two places that agree today may change their clocks on different days.
  const same = clock.resolvedOptions().timeZone === new Intl.DateTimeFormat().resolvedOptions().timeZone;
  // "Etc/GMT-9" is nine hours ahead of GMT: its name would mislead, its offset does not.
  const place = zone?.includes('/') && !zone.startsWith('Etc/') ? zone.split('/').at(-1) : undefined;
  const zoneAt = (ts: number) =>
    place === undefined
      ? (offset.formatToParts(ts).find(({ type }) => type === 'timeZoneName')?.value ?? 'GMT')
      : `${place.replaceAll('_', ' ')} time`;
  const dateTime = (ts: number) => `${day.format(ts)}, ${clock.format(ts)}`;
  return {
    clock: (ts) => clock.format(ts),
    dateTime,
    moment: (ts, reference) =>
      reference !== null && day.format(ts) === day.format(reference) ? clock.format(ts) : dateTime(ts),
    whose: zone === null ? 'this console’s time' : same ? '' : zoneAt(0),
    zoneAt,
  };
}

const built = new Map<string | null, PlantTime>();

/** Times in an IANA zone ("Asia/Seoul"); in this console's own when it is null or unknown here. */
export function timeIn(zone: string | null): PlantTime {
  const time = built.get(zone) ?? build(zone);
  built.set(zone, time);
  return time;
}
