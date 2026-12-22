import { useEffect, useSyncExternalStore } from 'react';
import { formatDuration } from '@/lib/time';
import { Button } from '@/ui/Button';
import { About, UNSEEN_CAUGHT } from './About';
import { attackNotes } from './attacks';
import { type Player, type PlayerState, SPEEDS } from './player';
import styles from './ReplayBar.module.css';

const TICK_MS = 100;

/** Where the detector stands with this attack. */
function progress({ scene, at }: PlayerState): string {
  const { attack, alarmAt } = scene;
  if (alarmAt !== null && at >= alarmAt) {
    const delay = alarmAt - attack.start_ts_ms;
    return delay < 0
      ? `Alarm ${formatDuration(-delay)} before the labelled start.`
      : `Alarm ${formatDuration(delay)} after it began.`;
  }
  if (at < attack.start_ts_ms) return 'Normal running, just before the attack.';
  return at <= attack.end_ts_ms ? 'Under way, no alarm yet.' : 'Missed: the detector raised no alarm.';
}

/** Says what this page is and what is really happening in it, and moves its time. Not part of the console. */
export function ReplayBar({ player }: { player: Player }) {
  const state = useSyncExternalStore(player.subscribe, player.getState);
  const { scene, number, at, playing, speed, done } = state;
  const last = number === player.total;
  const otherSpeed = SPEEDS.find((option) => option !== speed) ?? speed;

  useEffect(() => {
    let last = performance.now();
    const timer = setInterval(() => {
      const now = performance.now();
      player.tick(now - last);
      last = now;
    }, TICK_MS);
    return () => clearInterval(timer);
  }, [player]);

  return (
    <section className={styles.bar} aria-label="Replay">
      <div className={styles.text}>
        <p className={styles.what}>
          <strong>Recorded attacks on a test plant, not a live one.</strong> The detector was built with them
          in view. {player.time.dateTime(at)}
          {player.time.whose ? `, ${player.time.whose}` : ''}, attack {number} of {player.total}
        </p>
        <p className={styles.truth}>
          {attackNotes[scene.attack.id]} {progress(state)}
          {done && last
            ? ` That was the last one. It caught ${player.caught} of ${player.total}. On attacks it had not seen it caught ${UNSEEN_CAUGHT}.`
            : null}
        </p>
      </div>
      <div className={styles.controls}>
        {done ? null : (
          <>
            <Button onClick={() => player.setPlaying(!playing)}>{playing ? 'Pause' : 'Play'}</Button>
            <Button onClick={() => player.setSpeed(otherSpeed)}>Speed {speed}×</Button>
          </>
        )}
        {done && last ? (
          <Button onClick={() => window.location.assign(import.meta.env.BASE_URL)}>Start over</Button>
        ) : (
          <Button onClick={player.nextAttack}>Next attack</Button>
        )}
        <About player={player} />
      </div>
    </section>
  );
}
