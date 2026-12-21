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
  /** An alarm mark, in place of the icon. */
  mark?: ReactNode;
  /** Right-hand side: a count, a stale mark. */
  children?: ReactNode;
};

/** One line of the sidebar. Folded, only the icon shows; the label stays as its tooltip and accessible name. */
export function NavItem({ icon, label, onClick, current = false, shortcut, mark, children }: Props) {
  return (
    <button
      type="button"
      className={styles.item}
      title={label}
      onClick={onClick}
      {...(current ? { 'aria-current': 'page' as const } : {})}
    >
      {mark ?? <Icon name={icon} />}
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
