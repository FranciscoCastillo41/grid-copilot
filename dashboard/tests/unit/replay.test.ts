import { getResponse } from 'msw/utils/get-response';
import { describe, expect, it } from 'vitest';
import { incidentPageSchema, plantHistorySchema } from '@/api/schemas';
import type { components } from '@/gen/alerts-api';
import { trendRange } from '@/lib/trend';
import { fold } from '../../mocks/service';
import { attackNotes } from '../../replay/attacks';
import { createPlayer, scenesOf } from '../../replay/player';
import { recordingSchema } from '../../replay/recording';
import file from '../../replay/recording.json?raw';

type Incident = components['schemas']['Incident'];
const recording = recordingSchema.parse(JSON.parse(file));

const list = async (player: ReturnType<typeof createPlayer>): Promise<Incident[]> => {
  const response = await getResponse(player.handlers, new Request('http://localhost:3000/api/incidents'));
  return incidentPageSchema.parse(await response?.json()).incidents;
};

describe('the recording', () => {
  it('folds event by event into exactly the incidents the real service returned', () => {
    for (const incident of recording.incidents) {
      const folded = (incident.events ?? []).reduce<Incident | undefined>(fold, undefined);
      expect(folded).toEqual(incident);
    }
  });

  it('explains every alarm that plays, and never as if a model had answered', () => {
    const start = recording.attacks[0]?.start_ts_ms ?? 0;
    const played = recording.incidents.filter((i) => i.start_ts_ms >= start).map((i) => i.id);
    expect(recording.explanations.map((e) => e.incident_id)).toEqual(played);
    for (const { generator } of recording.explanations) {
      expect(generator.models.explainer).toBe('example text, no model');
    }
  });

  it('holds, second by second, the same readings each alarm was raised with', () => {
    const start = recording.attacks[0]?.start_ts_ms ?? 0;
    const played = recording.incidents.filter((i) => i.start_ts_ms >= start);
    for (const incident of played) {
      const { events } = incident;
      const range = trendRange(incident);
      const { ts_ms: at, evidence } = events?.[0]?.event ?? { ts_ms: 0, evidence: undefined };
      const block = recording.readings.find(
        (r) => r.start_ts_ms <= at && at < r.start_ts_ms + r.score.length * 1000,
      );
      expect(block?.start_ts_ms).toBeLessThanOrEqual(range.from);
      expect((block?.start_ts_ms ?? 0) + (block?.score.length ?? 0) * 1000).toBeGreaterThanOrEqual(
        range.to ?? 0,
      );
      const top = evidence?.top_tags?.slice(0, 3) ?? [];
      const checks = evidence?.checks?.map(({ check }) => check) ?? [];
      const compareTwo = ['speed command', 'upper tank valve command'];
      expect(top, checks.join()).toHaveLength(checks.every((check) => compareTwo.includes(check)) ? 2 : 3);
      for (const { tag, value } of top) {
        expect(block?.tags[tag]?.[(at - block.start_ts_ms) / 1000]).toBeCloseTo(value ?? Number.NaN, 2);
      }
    }
  });

  it('has one stretch of readings per attack, caught or missed', () => {
    expect(recording.readings).toHaveLength(recording.attacks.length);
  });

  it('holds a reading of every tag in use at every moment that plays, missed attacks included', () => {
    for (const { from, to, attack } of scenesOf(recording)) {
      const block = recording.readings.find(
        (r) => r.start_ts_ms <= from && to < r.start_ts_ms + r.score.length * 1000,
      );
      expect(block, attack.id).toBeDefined();
      expect(Object.keys(block?.sampled ?? {})).toEqual(recording.tags.map(({ tag }) => tag));
      for (const [tag, line] of Object.entries(block?.sampled ?? {})) {
        expect(line, tag).toHaveLength(Math.ceil((block?.score.length ?? 0) / recording.sample_s));
        expect(line, tag).not.toContain(null);
      }
    }
  });

  it('says what happened in every attack, and in no other', () => {
    expect(Object.keys(attackNotes)).toEqual(recording.attacks.map(({ id }) => id));
  });
});

describe('the player', () => {
  it('shows an attack the detector missed as missed', () => {
    const [first, second] = scenesOf(recording);
    expect(first?.alarmAt).not.toBeNull();
    const without = recording.incidents.filter((i) => i.opened_ts_ms !== second?.alarmAt);
    const missed = scenesOf({ ...recording, incidents: without }).filter(({ alarmAt }) => alarmAt === null);
    expect(missed.map(({ attack }) => attack.id)).toEqual(['A502']);
  });

  it('does not take an alarm from well before an attack for a catch', () => {
    const [attack] = recording.attacks;
    const early = recording.incidents
      .filter((i) => i.opened_ts_ms === scenesOf(recording)[0]?.alarmAt)
      .map((i) => ({ ...i, start_ts_ms: (attack?.start_ts_ms ?? 0) - 2_000 }));
    expect(scenesOf({ ...recording, incidents: early })[0]?.alarmAt).toBeNull();
  });

  it('raises the alarm when plant time reaches it, not before', async () => {
    const player = createPlayer(recording);
    const active = async () => (await list(player)).filter((i) => i.status !== 'resolved');
    const { alarmAt } = player.getState().scene;
    while (player.getState().at < (alarmAt ?? 0) - 1000) player.tick(100);
    expect(await active()).toEqual([]);
    player.tick(100);
    expect(await active()).toMatchObject([{ status: 'open', severity: 'low', explanations: 0 }]);
  });

  it('charts nothing that has not happened yet', async () => {
    const player = createPlayer(recording);
    const { alarmAt } = player.getState().scene;
    while (player.getState().at < (alarmAt ?? 0)) player.tick(100);
    const { at } = player.getState();
    const range = `from_ts_ms=${at - 60_000}&to_ts_ms=${at + 600_000}&tags=${recording.tags[0]?.tag}`;
    const url = `http://localhost:3000/api/plants/${recording.plant.id}/history?${range}`;
    const answer = await getResponse(player.handlers, new Request(url));
    const { newest_ts_ms, start_ts_ms, step_s, score, tags } = plantHistorySchema.parse(await answer?.json());
    expect(newest_ts_ms).toBe(at);
    expect(score.max).not.toHaveLength(0);
    for (const { min, max } of [score, ...tags]) {
      expect((start_ts_ms ?? 0) + (min.length - 1) * step_s * 1000).toBeLessThanOrEqual(at);
      expect(max).toHaveLength(min.length);
    }
  });

  it('stands still while paused, and a long sleep counts as one second', () => {
    const player = createPlayer(recording);
    const { at } = player.getState();
    player.setPlaying(false);
    player.tick(100);
    expect(player.getState().at).toBe(at);
    player.setPlaying(true);
    player.tick(3_600_000);
    expect(player.getState().at).toBe(at + 10_000);
  });

  it('waits at the end of an attack until the visitor moves on', () => {
    const player = createPlayer(recording);
    for (let i = 0; i < 1000; i += 1) player.tick(1000);
    const { scene, at, done, number } = player.getState();
    expect({ done, number, at }).toEqual({ done: true, number: 1, at: scene.to });
    player.nextAttack();
    expect(player.getState()).toMatchObject({ done: false, number: 2 });
  });

  it('loses no alarm when every attack is skipped, then ends', async () => {
    const player = createPlayer(recording);
    for (let i = 0; i < player.total; i += 1) player.nextAttack();
    expect(player.getState()).toMatchObject({ done: true, number: 12 });
    const incidents = await list(player);
    expect(incidents).toHaveLength(recording.incidents.length);
    expect(incidents.filter((i) => i.status === 'cleared')).toHaveLength(player.caught);
  });
});
