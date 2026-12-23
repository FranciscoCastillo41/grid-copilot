import { describe, expect, it } from 'vitest';
import { latestAnswer } from '@/api/explanation';
import { endedIn, type HandoverFacts, handover, handoverText } from '@/lib/handover';
import { timeIn } from '@/lib/time';
import { NOW, plant, resolved, shift, tags } from '../../mocks/data';

const HOUR = 3_600_000;
const [closed] = resolved();
const [flow] = shift();
if (!closed || !flow) throw new Error('no alarms');
const plants = [plant('hai-01'), plant('hai-02')];
const starting = plant('hai-02', { last_frame_ts_ms: 0, last_frame_age_s: null });

const answers: HandoverFacts['answers'] = new Map(
  shift().flatMap((incident) => {
    const answer = latestAnswer(incident.events ?? []);
    return answer.kind === 'answer' ? [[incident.id, { state: 'read', value: answer }] as const] : [];
  }),
);
const facts: HandoverFacts = {
  shift: '8h',
  plants,
  active: shift(),
  moreCleared: false,
  resolved: { state: 'read', value: { incidents: [], more: false, behind: null } },
  answers,
  unasked: 0,
  silences: new Map(),
  deafSince: null,
  tags: new Map(plants.map(({ id }) => [id, new Map(tags.map((tag) => [tag.tag, tag]))])),
  times: (id) => timeIn(id === 'hai-01' ? 'Asia/Seoul' : 'Europe/Berlin'),
};
const section = (change: Partial<HandoverFacts>, title: RegExp) => {
  const found = handover({ ...facts, ...change }).find((each) => title.test(each.title));
  if (!found) throw new Error(`no section ${title}`);
  return found;
};
const read = (change: object) => ({
  resolved: { state: 'read' as const, value: { incidents: [], more: false, behind: null, ...change } },
});

describe('resolved alarms', () => {
  const inside = { ...closed, end_ts_ms: NOW - 7 * HOUR };
  const before = { ...closed, end_ts_ms: NOW - 9 * HOUR };
  const ended = (alarms: (typeof closed)[], change = {}) =>
    endedIn('8h', { active: [], resolved: alarms, plants, ...change });

  it('are those that ended in these hours of their own plant’s clock', () => {
    expect(ended([inside, before])).toEqual([inside]);
    expect(endedIn('12h', { active: [], resolved: [inside, before], plants })).toEqual([inside, before]);
    const longAgo = [plant('hai-01', { last_frame_ts_ms: NOW + 100 * HOUR })];
    expect(ended([inside], { plants: longAgo })).toEqual([]);
  });

  it('come newest first, by when they opened', () => {
    const at = (id: string, opened: number) => ({ ...closed, id, opened_ts_ms: opened, end_ts_ms: NOW });
    const incidents = [at('older', NOW - 2 * HOUR), at('newer', NOW - HOUR)];
    expect(section(read({ incidents }), /^Resolved/).lines.map(({ key }) => key)).toEqual(['newer', 'older']);
  });

  it('do not hold one that came back', () => {
    expect(ended([inside], { active: [{ ...inside, status: 'open' }] })).toEqual([]);
  });

  it('cannot be placed in time for a plant with no data yet, and that is said', () => {
    expect(ended([{ ...inside, plant: 'hai-02' }], { plants: [starting] })).toEqual([]);
    expect(section({ plants: [starting] }, /^Resolved/).caveat).toMatch(/^None can be listed for hai-02/);
  });

  it('are never called none when they could not be read', () => {
    expect(section({ resolved: { state: 'failed' } }, /^Resolved/)).toMatchObject({
      empty: 'Could not be read.',
      failed: true,
    });
    expect(section({ resolved: { state: 'loading' } }, /^Resolved/).empty).toBe('Not read yet.');
    expect(section({}, /^Resolved/)).toMatchObject({ empty: 'None.', caveat: null, failed: false });
  });

  it('say when some may be missing', () => {
    expect(section(read({ more: true }), /^Resolved/).caveat).toMatch(/newest 200/);
    expect(section({ moreCleared: true }, /^Cleared/).caveat).toMatch(/newest 200/);
    expect(section(read({ behind: 'failed' }), /^Resolved/)).toMatchObject({
      caveat: 'The newest may be missing.',
      failed: true,
    });
  });

  it('say how each ended', () => {
    const swapped = { ...inside, end_reason: 'model_changed' as const };
    const [line] = section(read({ incidents: [swapped] }), /^Resolved/).lines;
    expect(line?.detail).toMatch(/lasted .*, until the detector was replaced\. .* Resolved by /);
  });
});

describe('alarms still going', () => {
  it('come most urgent first, with who has them', () => {
    const { lines } = section({}, /^Still/);
    expect(lines.map(({ word, subject }) => [word, subject])).toEqual([
      ['HIGH', { tag: 'P1_FT03' }],
      ['LOW', { tag: 'P2_VT01' }],
      ['LOW', { tag: 'P3_LIT01' }],
    ]);
    expect(lines[0]?.detail).toBe(
      'hai-01 · Boiler. Since 21 Dec 2026, 23:27:56, Seoul time (2 min). Not acknowledged.',
    );
    expect(lines[2]?.detail).toMatch(/Berlin time \(14 min\)\. Acknowledged by Dana\.$/);
  });

  it('may have ended when their plant sends nothing, which is a problem of its own', () => {
    const silences = new Map([['hai-02', { kind: 'plant', since: NOW } as const]]);
    expect(section({ silences }, /^Still/).lines[2]?.detail).toMatch(
      /Berlin time\. Acknowledged by Dana\. May have ended: its data is out of date\.$/,
    );
    expect(section({ silences }, /^Data/).lines).toMatchObject([
      {
        word: 'STALE',
        subject: { name: 'hai-02' },
        detail: 'No data since 21 Dec 2026, 15:30:00, Berlin time.',
      },
    ]);
  });

  it('nor are they known to go on at a plant with no data yet, or whose data ended', () => {
    const at = [plant('hai-01', { state: 'done' }), starting];
    const { lines } = section({ plants: at }, /^Still/);
    expect(lines[0]?.detail).toMatch(
      /Seoul time\. Not acknowledged\. The plant’s data ended before it did\.$/,
    );
    expect(lines[2]?.detail).toMatch(/Dana\. May have ended: its data is out of date\.$/);
    expect(section({ plants: at }, /^Data/).lines).toMatchObject([
      { subject: { name: 'hai-02' }, detail: 'No data has arrived yet.' },
    ]);
  });
});

describe('data problems', () => {
  const cut = { ...flow, status: 'cleared' as const, end_reason: 'stream_gap' as const, end_ts_ms: NOW };

  it('include an alarm cut short only during these hours', () => {
    const dataLines = (ago: number) =>
      section({ active: [{ ...cut, end_ts_ms: NOW - ago }] }, /^Data/).lines.length;
    expect([8 * HOUR, 8 * HOUR + 1000].map(dataLines)).toEqual([1, 0]);
  });

  it('do not doubt how an alarm ended once somebody has judged or resolved it', () => {
    for (const known of [{ verdict: 'real' as const }, { resolved: true }]) {
      const [line] = section({ active: [{ ...cut, ...known }] }, /^Data/).lines;
      expect(line?.detail).toMatch(/during an alarm on P1_FT03\.$/);
    }
  });

  it('include a console that hears nothing, and an alarm cut short', () => {
    const { lines } = section({ active: [cut], deafSince: NOW }, /^Data/);
    expect(lines.map(({ subject }) => subject)).toEqual([{ name: 'This console' }, { name: 'hai-01' }]);
    expect(lines[1]?.detail).toBe(
      'Data stopped at 21 Dec 2026, 23:30:00, Seoul time, during an alarm on P1_FT03. Nobody knows whether it recovered.',
    );
  });
});

describe('suspected cyberattack', () => {
  const alone = { active: [flow], answers: new Map([...answers].filter(([id]) => id === flow.id)) };

  it('is what the copilot says, never more than that', () => {
    const { lines, caveat } = section({}, /^Suspected/);
    expect(lines).toHaveLength(1);
    expect(lines[0]?.detail).toMatch(/Copilot: possible cyberattack, \w+ confidence\. Not confirmed\.$/);
    expect(caveat).toBe('3 alarms have no explanation.');
  });

  it('says when the copilot wrote before the alarm last came back or got worse', () => {
    const outdated: HandoverFacts['answers'] = new Map(
      [...answers].map(([id, answer]) => [
        id,
        answer.state === 'read' ? { ...answer, value: { ...answer.value, outdated: true } } : answer,
      ]),
    );
    expect(section({ answers: outdated }, /^Suspected/).lines[0]?.detail).toMatch(
      /Not confirmed\. Written before the alarm last came back or got worse\.$/,
    );
  });

  it('is all clear only when every explanation was read and named a cause', () => {
    expect(section(alone, /^Suspected/)).toMatchObject({ empty: 'The copilot suspects none.', caveat: null });
    const doubtful: [Partial<HandoverFacts>, RegExp][] = [
      [{ answers: new Map([[flow.id, { state: 'loading' }]]) }, /^1 explanation was not read\.$/],
      [{ answers: new Map([[flow.id, { state: 'failed' }]]) }, /^1 explanation was not read\.$/],
      [{ answers: new Map([[flow.id, { state: 'unreadable' }]]) }, /^1 explanation was not read\.$/],
      [{ unasked: 4 }, /^4 explanations were not read\.$/],
      [{ active: [{ ...flow, explanations: 0 }], answers: new Map() }, /^1 alarm has no explanation\.$/],
      [{ resolved: { state: 'failed' } }, /^Not every alarm that ended was looked at\.$/],
      [{ moreCleared: true }, /^Not every alarm that ended was looked at\.$/],
      [read({ behind: 'loading' }), /^Not every alarm that ended was looked at\.$/],
    ];
    for (const [change, doubt] of doubtful) {
      const { empty, caveat } = section({ ...alone, ...change }, /^Suspected/);
      expect(empty).toBe('None among the explanations that were read.');
      expect(caveat).toMatch(doubt);
    }
  });

  it('counts an alarm the copilot found no cause for', () => {
    const answer = alone.answers.get(flow.id);
    if (answer?.state !== 'read') throw new Error('no answer');
    const { explanation } = answer.value;
    const unknown = { ...explanation, cause: { ...explanation.cause, class: 'unknown' as const } };
    const value = { ...answer.value, explanation: unknown };
    const change = { ...alone, answers: new Map([[flow.id, { state: 'read' as const, value }]]) };
    expect(section(change, /^Suspected/).caveat).toBe('The copilot found no cause for 1 alarm.');
  });
});

it('the copied text holds everything on the page', () => {
  const text = handoverText({
    sections: handover({ ...facts, active: [flow], answers: new Map([...answers].slice(0, 1)) }),
    operator: 'Francisco',
    notes: ' Call Ana first. ',
    done: new Set([0]),
    now: NOW,
  });
  expect(text.replaceAll('GMT+00:00', 'GMT')).toMatchInlineSnapshot(`
    "Shift handover
    From Francisco, 21 Dec 2026, 14:30:00, GMT

    Data problems: None known.

    Still in alarm: 1
    - HIGH P1_FT03 Measured flowrate of the return water tank. hai-01 · Boiler. Since 21 Dec 2026, 23:27:56, Seoul time (2 min). Not acknowledged.

    Cleared, waiting to be resolved: None.

    Suspected cyberattack: The copilot suspects none.

    Resolved, ended in the last 8 hours: None.

    Notes:
    Call Ana first.

    [x] We went through every alarm still going
    [ ] We named who checks what in the field
    [ ] Work in progress and anything out of service is in the notes"
  `);
});
