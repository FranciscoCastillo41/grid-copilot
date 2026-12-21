import type { Freshness } from '@/lib/freshness';
import { formatAgo, formatDuration } from '@/lib/time';
import { AlarmGlyph } from './AlarmGlyph';
import styles from './PlantFreshness.module.css';

type Props = { freshness: Freshness };

function words(freshness: Freshness): string {
  switch (freshness.kind) {
    case 'live':
      return `Updated ${formatAgo(freshness.ageMs)}`;
    case 'starting':
      return 'Waiting for data';
    case 'ended':
      return 'Data ended';
    case 'stale': {
      const age = freshness.ageMs === null ? '' : ` for ${formatDuration(freshness.ageMs)}`;
      return `STALE, ${freshness.reason}${age}`;
    }
  }
}

/** How fresh a plant's data is, in words; the stale glyph only when it has stopped. */
export function PlantFreshness({ freshness }: Props) {
  return (
    <span className={styles.freshness}>
      {freshness.kind === 'stale' ? <AlarmGlyph alarm="stale" /> : null}
      {words(freshness)}
    </span>
  );
}
