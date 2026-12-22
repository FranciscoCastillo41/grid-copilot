import { shortcuts } from '@/lib/shortcuts';
import { SPANS, type SpanKey } from '@/lib/tagWindow';
import { Button } from '@/ui/Button';
import { Segments } from '@/ui/Segments';
import styles from './WindowControls.module.css';

type Props = {
  span: SpanKey;
  /** Whether it follows the newest reading. */
  latest: boolean;
  /** Whether older readings are held. */
  hasEarlier: boolean;
  onSpan: (span: SpanKey) => void;
  /** Moves by half of what is on screen, so that half stays to compare with. */
  onMove: (direction: 1 | -1) => void;
  onLatest: () => void;
};

const LABELS: Record<SpanKey, string> = { '10m': '10 min', '1h': '1 h', '4h': '4 h' };

/** How much time the trend shows, and which. Dragging the trend does the same. */
export function WindowControls({ span, latest, hasEarlier, onSpan, onMove, onLatest }: Props) {
  return (
    <div className={styles.controls}>
      <Segments
        legend="Time shown"
        options={(Object.keys(SPANS) as SpanKey[]).map((key) => ({ key, label: LABELS[key] }))}
        chosen={span}
        onChoose={onSpan}
      />
      <div className={styles.moves}>
        <Button quiet disabled={!hasEarlier} shortcut={shortcuts.earlier.keys} onClick={() => onMove(-1)}>
          Earlier
        </Button>
        <Button quiet disabled={latest} shortcut={shortcuts.later.keys} onClick={() => onMove(1)}>
          Later
        </Button>
        <Button quiet disabled={latest} shortcut={shortcuts.latest.keys} onClick={onLatest}>
          Latest
        </Button>
      </div>
    </div>
  );
}
