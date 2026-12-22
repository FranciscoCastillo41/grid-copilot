import type { components } from '@/gen/alerts-api';
import { verdicts } from './describe';
import type { Silence } from './freshness';
import { type AlarmKey, alarmKey, plantClocks, processName, topTag } from './incidents';
import { type Answer, causeInWords, OUTDATED } from './messages';
import { formatDuration, type PlantTime, timeIn } from './time';

type Schemas = components['schemas'];
type Incident = Schemas['Incident'];

const HOUR = 3_600_000;
const SHIFTS = { '8h': 8 * HOUR, '12h': 12 * HOUR } as const;
export const SHIFT_LABELS: Record<ShiftKey, string> = { '8h': '8 hours', '12h': '12 hours' };
export type ShiftKey = keyof typeof SHIFTS;
export const isShiftKey = (value: unknown): value is ShiftKey =>
  Object.keys(SHIFTS).some((key) => key === value);

/** Something the next shift has to know, in the same words on screen, on paper and in the copied text. */
export type Line = {
  key: string;
  /** The alarm it is about, if any. */
  incident: string | null;
  mark: { alarm: AlarmKey | 'stale'; cleared: boolean };
  word: 'HIGH' | 'LOW' | 'STALE';
  /** What it is about: a tag, a plant or this console. */
  subject: { tag: string } | { name: string };
  meaning: string;
  detail: string;
};
export type Section = {
  title: string;
  lines: readonly Line[];
  /** Said when there is nothing to list. */
  empty: string;
  /** What the list may leave out. */
  caveat: string | null;
  /** Something it needs could not be read: it can be asked for again. */
  failed: boolean;
};

/** What could not be read, or has not been read yet, is not empty. */
export type Read<T> = { state: 'read'; value: T } | { state: 'loading' | 'failed' };

export type HandoverFacts = {
  shift: ShiftKey;
  plants: readonly Schemas['Plant'][];
  /** Alarms not resolved yet. */
  active: readonly Incident[];
  moreCleared: boolean;
  resolved: Read<{
    incidents: readonly Incident[];
    more: boolean;
    /** Why the newest may be missing from it: it is being read again, or that failed. */
    behind: 'loading' | 'failed' | null;
  }>;
  /** The copilot's answer to each alarm that has one, by id. */
  answers: ReadonlyMap<string, Read<Answer> | { state: 'unreadable' }>;
  /** Alarms with an explanation that was not asked for. */
  unasked: number;
  /** Why what is known of a plant may be out of date; null while its data arrives. */
  silences: ReadonlyMap<string, Silence>;
  /** Since when this console hears nothing. */
  deafSince: number | null;
  tags: ReadonlyMap<string, ReadonlyMap<string, Schemas['Tag']>>;
  times: (plant: string) => PlantTime;
};

const count = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;
const sentences = (parts: readonly (string | null | false)[]) => parts.filter(Boolean).join(' ') || null;

/**
 * The resolved alarms that ended in the last hours of their own plant's clock. When each was resolved is in its
 * history only, on the server's clock, so one that ended earlier is not here.
 */
export function endedIn(
  shift: ShiftKey,
  {
    active,
    resolved,
    plants,
  }: Record<'active' | 'resolved', readonly Incident[]> & Pick<HandoverFacts, 'plants'>,
): Incident[] {
  const clocks = plantClocks(plants);
  // One that came back is in both lists until the resolved ones are read again.
  const going = new Set(active.map(({ id }) => id));
  return resolved.filter(({ id, plant, end_ts_ms }) => {
    const now = clocks.get(plant);
    return now !== undefined && !going.has(id) && (end_ts_ms ?? 0) >= now - SHIFTS[shift];
  });
}

const newestFirst = (a: Incident, b: Incident) => b.opened_ts_ms - a.opened_ts_ms;
const urgentFirst = (a: Incident, b: Incident) =>
  alarmKey(a.severity).localeCompare(alarmKey(b.severity)) || newestFirst(a, b);
const verdictOf = ({ verdict }: Incident) => (verdict ? verdicts[verdict] : 'No verdict');

/** The words for one alarm. Times carry their date: the page may be read tomorrow. */
function wording({ plants, silences, tags, times }: HandoverFacts) {
  const clocks = plantClocks(plants);
  const done = new Set(plants.filter(({ state }) => state === 'done').map(({ id }) => id));
  const at = (plant: string, ts: number) => `${times(plant).dateTime(ts)}, ${times(plant).zoneAt(ts)}`;
  const line = (incident: Incident, detail: string): Line => {
    const tag = topTag(incident);
    return {
      key: incident.id,
      incident: incident.id,
      mark: { alarm: alarmKey(incident.severity), cleared: incident.end_reason !== undefined },
      word: incident.severity === 'high' ? 'HIGH' : 'LOW',
      subject: tag === null ? { name: 'No tag' } : { tag },
      meaning: tags.get(incident.plant)?.get(tag ?? '')?.description ?? '',
      detail: `${incident.plant} · ${processName(tag)}. ${detail}`,
    };
  };
  const going = (incident: Incident): string => {
    const now = clocks.get(incident.plant);
    const doubt = done.has(incident.plant)
      ? 'The plant’s data ended before it did.'
      : silences.has(incident.plant) || now === undefined
        ? 'May have ended: its data is out of date.'
        : null;
    const lasting = doubt || now === undefined ? '' : ` (${formatDuration(now - incident.start_ts_ms)})`;
    const taken = incident.acknowledged
      ? `Acknowledged by ${incident.acknowledged_by ?? 'an operator'}.`
      : 'Not acknowledged.';
    return `Since ${at(incident.plant, incident.start_ts_ms)}${lasting}. ${taken}${doubt ? ` ${doubt}` : ''}`;
  };
  const ended = (incident: Incident): string => {
    const lasted = formatDuration((incident.end_ts_ms ?? incident.start_ts_ms) - incident.start_ts_ms);
    const how = {
      stream_gap: ', until the data stopped',
      model_changed: ', until the detector was replaced',
    };
    const reason = incident.end_reason;
    return `Began ${at(incident.plant, incident.start_ts_ms)}, lasted ${lasted}${reason && reason !== 'below_line' ? how[reason] : ''}. ${verdictOf(incident)}.`;
  };
  return { clocks, at, line, going, ended };
}

/** What may be wrong with everything below it: plants and a console that hear nothing, alarms cut short. */
function dataProblems(facts: HandoverFacts, ended: readonly Incident[]): Line[] {
  const { shift, plants, active, silences, deafSince } = facts;
  const { clocks, at } = wording(facts);
  const console = timeIn(null);
  const cutShort = [...active, ...ended].filter(
    ({ end_reason, end_ts_ms, plant }) =>
      end_reason === 'stream_gap' &&
      (end_ts_ms ?? 0) >= (clocks.get(plant) ?? Number.POSITIVE_INFINITY) - SHIFTS[shift],
  );
  const problems = [
    ...(deafSince === null
      ? []
      : [
          {
            name: 'This console',
            detail: `No new alarms have arrived since ${console.dateTime(deafSince)}, ${console.zoneAt(deafSince)}.`,
          },
        ]),
    ...plants.flatMap(({ id }) => {
      const now = clocks.get(id);
      if (now === undefined) return [{ name: id, detail: 'No data has arrived yet.' }];
      return silences.get(id)?.kind === 'plant'
        ? [{ name: id, detail: `No data since ${at(id, now)}.` }]
        : [];
    }),
    ...cutShort.map((incident) => ({
      name: incident.plant,
      detail: `Data stopped at ${at(incident.plant, incident.end_ts_ms ?? 0)}, during an alarm on ${topTag(incident) ?? 'no known tag'}.${incident.verdict || incident.resolved ? '' : ' Nobody knows whether it recovered.'}`,
    })),
  ];
  return problems.map(({ name, detail }) => ({
    key: `${name} ${detail}`,
    incident: null,
    mark: { alarm: 'stale', cleared: false },
    word: 'STALE',
    subject: { name },
    meaning: '',
    detail,
  }));
}

/** What the copilot suspects, and how much of it could be looked at: silence here must not pass for all clear. */
function suspectedAttacks(facts: HandoverFacts, ended: readonly Incident[]): Section {
  const { active, moreCleared, resolved, answers, unasked } = facts;
  const { line } = wording(facts);
  const known = [...active, ...ended];
  const lines = known.flatMap((incident) => {
    const answer = answers.get(incident.id);
    if (answer?.state !== 'read' || answer.value.explanation.cause.class !== 'possible_cyberattack')
      return [];
    const { explanation, outdated } = answer.value;
    const confirmed = incident.verdict ? verdictOf(incident) : 'Not confirmed';
    return [
      line(
        incident,
        `Copilot: ${causeInWords(explanation.cause).toLowerCase()}. ${confirmed}.${outdated ? ` ${OUTDATED}` : ''}`,
      ),
    ];
  });
  const all = [...answers.values()];
  const unread = all.filter(({ state }) => state !== 'read').length + unasked;
  const unknown = all.filter(
    (answer) => answer.state === 'read' && answer.value.explanation.cause.class === 'unknown',
  ).length;
  const unexplained = known.filter(({ explanations }) => explanations === 0).length;
  const caveat = sentences([
    unread > 0 && `${count(unread, 'explanation was', 'explanations were')} not read.`,
    unknown > 0 && `The copilot found no cause for ${count(unknown, 'alarm', 'alarms')}.`,
    unexplained > 0 && `${count(unexplained, 'alarm has', 'alarms have')} no explanation.`,
    (moreCleared || resolved.state !== 'read' || resolved.value.more || resolved.value.behind !== null) &&
      'Not every alarm that ended was looked at.',
  ]);
  return {
    title: 'Suspected cyberattack',
    lines,
    empty: caveat ? 'None among the explanations that were read.' : 'The copilot suspects none.',
    caveat,
    failed: all.some(({ state }) => state === 'failed'),
  };
}

function resolvedAlarms(facts: HandoverFacts, ended: readonly Incident[]): Section {
  const { shift, plants, resolved } = facts;
  const { clocks, line, ended: how } = wording(facts);
  const { more, behind } = resolved.state === 'read' ? resolved.value : { more: false, behind: null };
  const noClock = plants.filter(({ id }) => !clocks.has(id)).map(({ id }) => id);
  return {
    title: `Resolved, ended in the last ${SHIFT_LABELS[shift]}`,
    lines: ended
      .toSorted(newestFirst)
      .map((i) => line(i, `${how(i)} Resolved by ${i.resolved_by ?? 'an operator'}.`)),
    empty: { read: 'None.', loading: 'Not read yet.', failed: 'Could not be read.' }[resolved.state],
    caveat: sentences([
      behind !== null && 'The newest may be missing.',
      more && 'Only the newest 200 resolved alarms were looked at.',
      noClock.length > 0 && `None can be listed for ${noClock.join(', ')}: no data has arrived yet.`,
    ]),
    failed: resolved.state === 'failed' || behind === 'failed',
  };
}

/** What the next shift needs, in the order it needs it (operator-dashboard.md 3.3). */
export function handover(facts: HandoverFacts): Section[] {
  const { shift, plants, active, moreCleared, resolved } = facts;
  const { line, going, ended } = wording(facts);
  const recent = endedIn(shift, {
    active,
    plants,
    resolved: resolved.state === 'read' ? resolved.value.incidents : [],
  });
  const urgent = active.toSorted(urgentFirst);
  return [
    {
      title: 'Data problems',
      lines: dataProblems(facts, recent),
      empty: 'None known.',
      caveat: null,
      failed: false,
    },
    {
      title: 'Still in alarm',
      lines: urgent.filter((i) => i.end_reason === undefined).map((i) => line(i, going(i))),
      empty: 'No alarm is going on.',
      caveat: null,
      failed: false,
    },
    {
      title: 'Cleared, waiting to be resolved',
      lines: urgent.filter((i) => i.end_reason !== undefined).map((i) => line(i, ended(i))),
      empty: 'None.',
      caveat: moreCleared ? 'There are older ones: only the newest 200 are listed.' : null,
      failed: false,
    },
    suspectedAttacks(facts, recent),
    resolvedAlarms(facts, recent),
  ];
}

/** What to go through together before leaving. */
export const CHECKS = [
  'We went through every alarm still going',
  'We named who checks what in the field',
  'Work in progress and anything out of service is in the notes',
] as const;

const subjectOf = ({ subject }: Line) => ('tag' in subject ? subject.tag : subject.name);

type Paper = {
  sections: readonly Section[];
  operator: string;
  notes: string;
  done: ReadonlySet<number>;
  now: number;
};

/** "From Francisco, 21 Dec 2026, 14:30:00, GMT+01:00". */
export function signature(operator: string, now: number): string {
  const console = timeIn(null);
  return `From ${operator || 'the control room'}, ${console.dateTime(now)}, ${console.zoneAt(now)}`;
}

/** The whole handover as plain text, for a log book or a message. */
export function handoverText({ sections, operator, notes, done, now }: Paper): string {
  return [
    'Shift handover',
    signature(operator, now),
    ...sections.flatMap(({ title, lines, empty, caveat }) => [
      '',
      `${title}: ${lines.length === 0 ? empty : lines.length}`,
      ...lines.map((each) => {
        const what = [each.word, subjectOf(each), each.meaning].filter(Boolean).join(' ');
        return `- ${what}. ${each.detail}`;
      }),
      ...(caveat ? [caveat] : []),
    ]),
    '',
    'Notes:',
    notes.trim() || 'None.',
    '',
    ...CHECKS.map((check, i) => `[${done.has(i) ? 'x' : ' '}] ${check}`),
  ].join('\n');
}
