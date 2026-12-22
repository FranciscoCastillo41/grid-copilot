import styles from './Icon.module.css';

const PATHS = {
  search: 'M7 11.5a4.5 4.5 0 1 0 0-9 4.5 4.5 0 0 0 0 9ZM10.5 10.5l3 3',
  overview: 'M2.5 2.5h4v4h-4ZM9.5 2.5h4v4h-4ZM2.5 9.5h4v4h-4ZM9.5 9.5h4v4h-4Z',
  handover: 'M2.5 5.5h9M9 3l2.5 2.5L9 8M13.5 10.5h-9M7 8 4.5 10.5 7 13',
  active: 'M8 2.5a4 4 0 0 0-4 4V10l-1.5 2h11L12 10V6.5a4 4 0 0 0-4-4ZM6.5 14h3',
  open: 'M8 13.5a5.5 5.5 0 1 0 0-11 5.5 5.5 0 0 0 0 11ZM8 5v3.5M8 11h.01',
  acknowledged: 'M8 13.5a5.5 5.5 0 1 0 0-11 5.5 5.5 0 0 0 0 11ZM5.5 8.2l1.7 1.7 3.3-3.6',
  cleared: 'M8 13.5a5.5 5.5 0 1 0 0-11 5.5 5.5 0 0 0 0 11ZM5.5 8h5',
  resolved: 'M2.5 3h11v3h-11ZM3.5 6v7h9V6M6.5 8.5h3',
  plant: 'M2.5 13.5v-6l4 2.5V7.5l4 2.5V2.5h3v11Z',
  keyboard: 'M1.5 4h13v8h-13ZM4 6.5h.01M8 6.5h.01M12 6.5h.01M5 9.5h6',
  sidebar: 'M2 3h12v10H2ZM6 3v10',
} as const;

export type IconName = keyof typeof PATHS;
type Props = { name: IconName };

/** One stroke icon set (DESIGN.md 9), always beside a label or a tooltip. */
export function Icon({ name }: Props) {
  return (
    <svg viewBox="0 0 16 16" className={styles.icon} aria-hidden="true">
      <path d={PATHS[name]} />
    </svg>
  );
}
