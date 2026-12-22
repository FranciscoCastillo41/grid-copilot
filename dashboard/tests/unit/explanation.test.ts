import { describe, expect, it } from 'vitest';
import { latestAnswer } from '@/api/explanation';
import { explanationSchema } from '@/api/schemas';
import type { components } from '@/gen/alerts-api';
import { type Facts, fieldMessage, logEntry, securityPack } from '@/lib/messages';
import { timeIn } from '@/lib/time';
import { logged, NOW, shift, tags } from '../../mocks/data';

const goldens = import.meta.glob('../../../contracts/fixtures/explanation/*.json', {
  eager: true,
  import: 'default',
});

const [first] = shift();
if (!first?.events) throw new Error('no alarm');
const incident = { ...first, events: first.events };
const byName = new Map(tags.map((tag): [string, components['schemas']['Tag']] => [tag.tag, tag]));

const facts: Facts = {
  incident,
  tags: byName,
  answer: null,
  silence: null,
  operator: '',
  time: timeIn('Asia/Seoul'),
};

it.each(Object.entries(goldens))('reads the golden explanation %s', (_path, golden) => {
  expect(golden).toMatchObject(explanationSchema.parse(golden));
});

it('covers both kinds of golden explanation', () => {
  expect(Object.keys(goldens)).toHaveLength(2);
});

describe('the latest answer', () => {
  it('is none before the copilot has written', () => {
    expect(latestAnswer(incident.events.slice(0, 1))).toEqual({ kind: 'none' });
  });

  it('is outdated once the alarm comes back, and not by an acknowledgement', () => {
    const then = (kind: 'acknowledged' | 'reopened') =>
      latestAnswer([...incident.events, logged(incident, kind, 9999, NOW)]);
    expect(then('acknowledged')).toMatchObject({ kind: 'answer', outdated: false });
    expect(then('reopened')).toMatchObject({ kind: 'answer', outdated: true });
  });
});

describe('messages without a copilot', () => {
  it('still tell the field where to go and what to compare', () => {
    expect(fieldMessage(facts)).toMatchInlineSnapshot(`
      "hai-01, boiler. Alarm since 23:27:56, Seoul time.

      Readings at 23:28:00:
      - P1_FT03 (Measured flowrate of the return water tank): 558.8 mmH2O, normal 212.0 to 348.0 mmH2O
      - P1_FCV03Z (Current position of the FCV03 valve): 63.0 %, normal 45.3 to 72.5 %
      - P1_LIT01 (Water level of the return water tank): 397.5 mm, normal 374.3 to 432.3 mm

      Please check:
      1. Compare P1_FT03 with its local gauge.

      Look only, change nothing. Report back to the control room."
    `);
  });

  it('still give OT security times, readings and ids', () => {
    expect(
      securityPack({ ...facts, incident: { ...incident, events: [] }, operator: 'Ana' }),
    ).toMatchInlineSnapshot(`
      "Suspected cyberattack: hai-01, boiler
      Raised by Ana. Not confirmed.

      In alarm from: 2026-12-21T14:27:56.000Z
      In alarm until: still going
      Anomaly score: 8.42 at its peak, alarm line 2.95

      Readings at 2026-12-21T14:28:00.000Z:
      - P1_FT03 (Measured flowrate of the return water tank): 558.8 mmH2O, normal 212.0 to 348.0 mmH2O
      - P1_FCV03Z (Current position of the FCV03 valve): 63.0 %, normal 45.3 to 72.5 %
      - P1_LIT01 (Water level of the return water tank): 397.5 mm, normal 374.3 to 432.3 mm

      Copilot: no explanation.

      What people did:
      - Nothing recorded yet

      Incident id: 000000000000000000000069
      Trace id: none
      Detector: 2c69d04abf3786cc21555d14fe502374f907b01447455a9770e0728ad56a7b82"
    `);
  });

  it('draft a log entry for an alarm that is still going without inventing an end', () => {
    expect(logEntry(incident, null, timeIn('Asia/Seoul'))).toBe(
      'P1_FT03 in alarm from 23:27:56, Seoul time, peak 2.9 times the alarm line.',
    );
  });
});

describe('messages never claim more than is known', () => {
  const answer = latestAnswer(incident.events);
  if (answer.kind !== 'answer') throw new Error('no answer');
  const fallback = { ...answer.explanation, generator: { kind: 'fallback' as const } };

  it('once the data stops, nothing is still going', () => {
    const silence = { kind: 'plant' as const, since: NOW - 184_000 };
    expect(securityPack({ ...facts, silence })).toContain(
      'In alarm until: unknown, no data since 2026-12-21T14:26:56',
    );
    expect(fieldMessage({ ...facts, silence })).toContain('Our data stopped at 23:26:56.');
  });

  it('an outdated answer says so everywhere it goes', () => {
    const outdated = { ...answer, outdated: true };
    expect(securityPack({ ...facts, answer: outdated })).toContain('Written before the alarm last came back');
    expect(logEntry(incident, outdated, timeIn('Asia/Seoul'))).toContain('before the alarm last came back');
  });

  it('a fallback is not passed on as an answer', () => {
    const pack = securityPack({ ...facts, answer: { ...answer, explanation: fallback } });
    expect(pack).toContain('Copilot: no checked answer.');
    expect(pack).not.toContain('confidence');
  });

  it('an answer lends the field message its checks', () => {
    expect(fieldMessage({ ...facts, answer })).toContain(
      '2. Look for a matching fall in the P1_LIT01 trend.',
    );
  });
});
