import type { ReactNode } from 'react';
import styles from './Message.module.css';

type Props = { children: ReactNode };

/** One quiet sentence where a panel has nothing to list (DESIGN.md 8.9 "empty"). */
export function Message({ children }: Props) {
  return <p className={styles.message}>{children}</p>;
}
