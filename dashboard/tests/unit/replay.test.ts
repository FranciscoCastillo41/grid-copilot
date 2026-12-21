import { getResponse } from 'msw/utils/get-response';
import { describe, expect, it } from 'vitest';
import { incidentPageSchema } from '@/api/schemas';
import type { components } from '@/gen/alerts-api';
import { fold } from '../../mocks/service';
import { attackNotes } from '../../replay/attacks';
import { createPlayer, scenesOf } from '../../replay/player';
import { readRecording } from '../../replay/recording';

type Incident = components['schemas']['Incident'];
const recording = readRecording();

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

  it('says what happened in every attack, and in no other', () => {
    expect(Object.keys(attackNotes)).toEqual(recording.attacks.map(({ id }) => id));
  });
});

describe('the player', () => {
  it('shows the attacks the detector missed as missed', () => {
    const missed = scenesOf(recording).filter(({ alarmAt }) => alarmAt === null);
    expect(missed.map(({ attack }) => attack.id)).toEqual(['A506', 'A509']);
  });

  it('raises the alarm when plant time reaches it, not before', async () => {
    const player = createPlayer(recording);
    const active = async () => (await list(player)).filter((i) => i.status !== 'resolved');
    const { alarmAt } = player.getState().scene;
    while (player.getState().at < (alarmAt ?? 0) - 1000) player.tick(100);
    expect(await active()).toEqual([]);
    player.tick(100);
    expect(await active()).toMatchObject([{ status: 'open', severity: 'high', explanations: 1 }]);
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
