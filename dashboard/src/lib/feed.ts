import type { components } from '@/gen/alerts-api';
import { processName, topTag } from './incidents';

type Incident = components['schemas']['Incident'];

export type SectionKey = 'open' | 'acknowledged' | 'cleared' | 'resolved';
export type FeedRow =
  | { type: 'section'; key: SectionKey; count: number }
  | { type: 'group'; key: string; incidents: readonly Incident[]; expanded: boolean }
  | { type: 'alert'; key: string; incident: Incident; grouped: boolean };

const SECTIONS: readonly SectionKey[] = ['open', 'acknowledged', 'cleared', 'resolved'];

export const isSectionKey = (value: unknown): value is SectionKey => SECTIONS.some((key) => key === value);

/** An alarm flood by the usual definition: more than 10 alarms in 10 minutes for one operator. */
const BURST_COUNT = 10;
const BURST_WINDOW_MS = 10 * 60 * 1000;

const rank = (incident: Incident) => (incident.severity === 'high' ? 0 : 1);
const byNewest = (a: Incident, b: Incident) => b.opened_ts_ms - a.opened_ts_ms || a.id.localeCompare(b.id);
const byPriorityThenNewest = (a: Incident, b: Incident) => rank(a) - rank(b) || byNewest(a, b);

/** How many alarms opened in the last 10 minutes of their plant's clock. */
export function recentCount(incidents: readonly Incident[], clocks: ReadonlyMap<string, number>): number {
  return incidents.filter((i) => {
    const now = clocks.get(i.plant);
    return now !== undefined && now - i.opened_ts_ms <= BURST_WINDOW_MS;
  }).length;
}

export const isBurst = (recent: number): boolean => recent > BURST_COUNT;

type Group = { key: string; incidents: readonly Incident[] };

/**
 * Which burst each alarm belongs to: same plant and process, each opened within 10 minutes of the one before. Worked
 * out before the list is split into sections, so acknowledging an alarm does not rename the group it leaves.
 */
function bursts(incidents: readonly Incident[]): Map<string, string> {
  const burstOf = new Map<string, string>();
  const latest = new Map<string, { burst: string; opened: number }>();
  for (const incident of [...incidents].sort((a, b) => a.opened_ts_ms - b.opened_ts_ms)) {
    const place = `${incident.plant}/${processName(topTag(incident))}`;
    const last = latest.get(place);
    const joins = last !== undefined && incident.opened_ts_ms - last.opened <= BURST_WINDOW_MS;
    const burst = joins ? last.burst : incident.id;
    burstOf.set(incident.id, burst);
    latest.set(place, { burst, opened: incident.opened_ts_ms });
  }
  return burstOf;
}

/** `sorted` is in feed order, and groups come out in the order of their first alarm: a high one is never buried. */
const groupSection = (
  section: SectionKey,
  sorted: readonly Incident[],
  burstOf: ReadonlyMap<string, string>,
): Group[] =>
  [...Map.groupBy(sorted, ({ id }) => `${section}/${burstOf.get(id) ?? id}`)].map(([key, incidents]) => ({
    key,
    incidents,
  }));

const alertRow = (incident: Incident, grouped: boolean): FeedRow => ({
  type: 'alert',
  key: incident.id,
  incident,
  grouped,
});

function groupRows(
  { key, incidents }: Group,
  { expanded, selected }: { expanded: ReadonlySet<string>; selected: string | null },
): FeedRow[] {
  if (incidents.length === 1) return incidents.map((incident) => alertRow(incident, false));
  const open = expanded.has(key) || incidents.slice(1).some((i) => i.id === selected);
  const header: FeedRow = { type: 'group', key, incidents, expanded: open };
  return open ? [header, ...incidents.map((incident) => alertRow(incident, true))] : [header];
}

/**
 * The feed, top to bottom: new, acknowledged, cleared; inside each, priority then newest. Resolved ones are history,
 * newest first. Empty sections vanish.
 * A group opens by itself when the selected alarm is inside it, except for its first one, which stands for it.
 */
export function buildFeed(
  incidents: readonly Incident[],
  options: { burst: boolean; expanded: ReadonlySet<string>; selected: string | null },
): FeedRow[] {
  const burstOf = bursts(options.burst ? incidents : []);
  return SECTIONS.flatMap((section): FeedRow[] => {
    const members = incidents
      .filter((i) => i.status === section)
      .sort(section === 'resolved' ? byNewest : byPriorityThenNewest);
    if (members.length === 0) return [];
    const header: FeedRow = { type: 'section', key: section, count: members.length };
    if (!options.burst) return [header, ...members.map((incident) => alertRow(incident, false))];
    return [header, ...groupSection(section, members, burstOf).flatMap((group) => groupRows(group, options))];
  });
}

/** Case-insensitive match on plant, process, priority word or any top tag. Every word must match something. */
export function matchesFilter(incident: Incident, filter: string): boolean {
  const tags = incident.evidence?.top_tags?.map((t) => t.tag) ?? [];
  const text = [incident.plant, incident.severity, processName(topTag(incident)), ...tags]
    .join(' ')
    .toLowerCase();
  return filter
    .toLowerCase()
    .split(/\s+/)
    .every((word) => text.includes(word));
}

/** The incident a row stands for: a closed group is its first alarm; a section or an open group is none. */
export function rowIncident(row: FeedRow): Incident | null {
  if (row.type === 'alert') return row.incident;
  if (row.type === 'group' && !row.expanded) return row.incidents[0] ?? null;
  return null;
}

/** The alarm `step` rows from the selected one. With nothing selected, or a selection that left, the first. */
export function moveSelection(
  rows: readonly FeedRow[],
  selected: string | null,
  step: 1 | -1,
): string | null {
  const ids = rows.map((row) => rowIncident(row)?.id).filter((id) => id !== undefined);
  const at = selected === null ? -1 : ids.indexOf(selected);
  if (at === -1) return ids[0] ?? null;
  return ids[Math.min(ids.length - 1, Math.max(0, at + step))] ?? null;
}

/** The next unacknowledged alarm in feed order after the selected one, wrapping round. */
export function nextNew(rows: readonly FeedRow[], selected: string | null): string | null {
  const incidents = rows.flatMap((row) =>
    row.type === 'group' && !row.expanded ? row.incidents : row.type === 'alert' ? [row.incident] : [],
  );
  const fresh = incidents.filter((i) => i.status === 'open').map((i) => i.id);
  const at = selected === null ? -1 : fresh.indexOf(selected);
  return fresh[(at + 1) % fresh.length] ?? null;
}
