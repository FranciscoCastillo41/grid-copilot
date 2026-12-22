import type { components } from '@/gen/alerts-api';
import { timeIn } from '@/lib/time';
import type { Memory } from '../mocks/history';
import { createService } from '../mocks/service';
import type { Recording } from './recording';

type Schemas = components['schemas'];
type Alert = Schemas['Alert'];
type Incident = Schemas['Incident'];

/** Quiet time kept before each attack and after its alarm cleared. The hours between attacks are skipped. */
const LEAD_MS = 20_000;
const TAIL_MS = 15_000;
/** The labels can start a second after the command has already moved. An alarm earlier than that is not a catch. */
const LABEL_LAG_MS = 1_000;
/** The longest step one tick may take: a laptop that slept must not wake up three attacks later. */
const MAX_STEP_MS = 1_000;
/** Who judged the alarms from before the replay. The dataset's labels did, and the console says so. */
const LABELS = 'HAI labels';

export const SPEEDS = [1, 10] as const;
export type Speed = (typeof SPEEDS)[number];

type Scene = {
  attack: Recording['attacks'][number];
  /** When the detector's alarm opened; null for an attack it missed. */
  alarmAt: number | null;
  from: number;
  to: number;
};

export type PlayerState = {
  scene: Scene;
  /** Counted from 1. */
  number: number;
  /** Plant time. */
  at: number;
  playing: boolean;
  speed: Speed;
  /** This attack has played out. Time stands still, so its outcome can be read, until the visitor moves on. */
  done: boolean;
};

/** One stretch of plant time per labelled attack: from shortly before it until its alarm has cleared. */
export function scenesOf({ attacks, incidents }: Recording): Scene[] {
  return attacks.map((attack) => {
    const from = attack.start_ts_ms - LEAD_MS;
    const alarm = incidents.find(
      (i) => i.start_ts_ms >= attack.start_ts_ms - LABEL_LAG_MS && i.start_ts_ms <= attack.end_ts_ms,
    );
    const lastEvent = Math.max(attack.end_ts_ms, ...(alarm?.events ?? []).map(({ event }) => event.ts_ms));
    return { attack, alarmAt: alarm?.opened_ts_ms ?? null, from, to: lastEvent + TAIL_MS };
  });
}

/** An alarm from before the replay, closed the way the labels judge it. */
function closed(incident: Incident): Incident {
  return {
    ...incident,
    status: 'resolved',
    acknowledged: true,
    acknowledged_by: LABELS,
    resolved: true,
    resolved_by: LABELS,
    verdict: 'real',
    verdict_by: LABELS,
  };
}

/** The recorded events in plant time, each explanation right behind the event it explains. */
function timeline(recording: Recording, from: number): Alert[] {
  const written = new Map(recording.explanations.map((e) => [e.trace_id, e]));
  return recording.incidents
    .filter((incident) => incident.start_ts_ms >= from)
    .flatMap((incident) => (incident.events ?? []).map(({ event }) => event))
    .sort((a, b) => a.ts_ms - b.ts_ms)
    .flatMap((event) => {
      const explanation = event.trace_id === undefined ? undefined : written.get(event.trace_id);
      if (!explanation) return [event];
      const { evidence: _, ...facts } = event;
      return [event, { ...facts, kind: 'explained', explanation }];
    });
}

/** What the service would remember at `newest`: the readings recorded around each attack. */
function memoryOf({ plant, readings, sample_s }: Recording, newest: number): Memory {
  return {
    oldest: readings[0]?.start_ts_ms ?? newest,
    newest,
    line: plant.line,
    read(tag, ts) {
      for (const { start_ts_ms, score, tags, sampled } of readings) {
        const second = (ts - start_ts_ms) / 1000;
        const line = tag === null ? score : tags[tag];
        // The seconds between two samples find nothing in there: they have no reading.
        const value = line ? line[second] : sampled[tag ?? '']?.[second / sample_s];
        if (value !== undefined) return value;
      }
      return null;
    },
  };
}

/** Plays a recording into an alert service that lives in the page. Time only moves when `tick` is called. */
export function createPlayer(recording: Recording) {
  const scenes = scenesOf(recording);
  const first = scenes[0];
  if (!first) throw new Error('the recording has no attacks');
  const start = first.from;
  const events = timeline(recording, start);
  let next = 0;
  let state: PlayerState = { scene: first, number: 1, at: start, playing: true, speed: 10, done: false };
  const watchers = new Set<() => void>();

  const service = createService({
    incidents: recording.incidents.filter((i) => i.start_ts_ms < start).map(closed),
    tags: recording.tags,
    now: () => state.at,
    memory: () => memoryOf(recording, state.at),
    plants: () => [
      {
        ...recording.plant,
        state: state.done && state.number === scenes.length ? 'done' : 'running',
        last_frame_ts_ms: state.at,
        last_frame_at: new Date().toISOString(),
        last_frame_age_s: 0,
        frames: Math.round((state.at - start) / 1000),
        frames_unscored: 0,
        frames_shed: 0,
      },
    ],
  });

  const set = (change: Partial<PlayerState>) => {
    state = { ...state, ...change };
    for (const watcher of watchers) watcher();
  };

  function moveTo(at: number): void {
    set({ at });
    for (let event = events[next]; event && event.ts_ms <= at; event = events[next]) {
      service.append(event);
      next += 1;
    }
  }

  /** Plays out what is left of this attack at once and goes to the next one. */
  function nextAttack(): void {
    moveTo(state.scene.to);
    const scene = scenes[state.number];
    if (!scene) {
      set({ done: true });
      return;
    }
    set({ scene, number: state.number + 1, playing: true, done: false });
    moveTo(scene.from);
  }

  return {
    handlers: service.handlers,
    time: timeIn(recording.plant.time_zone),
    total: scenes.length,
    caught: scenes.filter(({ alarmAt }) => alarmAt !== null).length,
    getState: () => state,
    subscribe(watcher: () => void) {
      watchers.add(watcher);
      return () => {
        watchers.delete(watcher);
      };
    },
    tick(elapsedMs: number): void {
      if (!state.playing || state.done) return;
      const { to } = state.scene;
      moveTo(Math.min(to, state.at + Math.min(elapsedMs, MAX_STEP_MS) * state.speed));
      if (state.at === to) set({ done: true });
    },
    nextAttack,
    setPlaying: (playing: boolean) => set({ playing }),
    setSpeed: (speed: Speed) => set({ speed }),
  };
}

export type Player = ReturnType<typeof createPlayer>;
