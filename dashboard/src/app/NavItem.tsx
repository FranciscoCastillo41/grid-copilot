import type { ReactNode } from 'react';
import { Kbd } from '@/ui/Kbd';
import { Icon, type IconName } from './Icon';
import styles from './Nav.module.css';

type Props = {
  icon: IconName;
  label: string;
  onClick: () => void;
  current?: boolean;
  shortcut?: string;
  /** Right-hand side: a count, an alarm mark. */
  children?: ReactNode;
};

/** One line of the sidebar. Folded, only the icon shows; the label stays as its tooltip and accessible name. */
export function NavItem({ icon, label, onClick, current = false, shortcut, children }: Props) {
  return (
    <button
      type="button"
      className={styles.item}
      title={label}
      onClick={onClick}
      {...(current ? { 'aria-current': 'page' as const } : {})}
    >
      <Icon name={icon} />
      <span className={styles.label}>{label}</span>{' '}
      {shortcut ? (
        <span className={styles.hint} aria-hidden="true">
          <Kbd keys={shortcut} />
        </span>
      ) : null}
      {children}
    </button>
  );
}
