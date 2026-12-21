import { alarms } from '@/gen/tokens';
import styles from './AlarmGlyph.module.css';

type Props = {
  alarm: keyof typeof alarms;
  /** Drawn as a grey outline: the alarm has cleared (DESIGN.md 2.3). */
  cleared?: boolean;
};

const NAMES = {
  p1: 'Priority 1 alarm, high',
  p2: 'Priority 2 alarm, low',
  stale: 'Stale data',
} as const;

const SHAPES = {
  square: <rect x="1" y="1" width="14" height="14" rx="2" />,
  triangle: <path d="M8 0 16 16H0Z" />,
  'dashed-circle': <circle cx="8" cy="8" r="7" strokeDasharray="2.5 1.5" />,
} as const;

/** The only thing that may draw alarm colour: shape, number and accessible name, never colour alone. */
export function AlarmGlyph({ alarm, cleared = false }: Props) {
  const { shape, mark } = alarms[alarm];
  return (
    <svg
      viewBox="0 0 16 16"
      className={`${styles.glyph} ${cleared ? styles.cleared : styles[alarm]}`}
      role="img"
      aria-label={cleared ? `${NAMES[alarm]}, cleared` : NAMES[alarm]}
    >
      {SHAPES[shape]}
      <text x="8" y={shape === 'triangle' ? 14 : 12} textAnchor="middle" className={styles[shape]}>
        {mark}
      </text>
    </svg>
  );
}
