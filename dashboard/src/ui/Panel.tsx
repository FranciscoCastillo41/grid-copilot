import type { ReactNode } from 'react';
import styles from './Panel.module.css';

type Props = {
  title: string;
  /** Beside the title: counts, freshness. */
  meta?: ReactNode;
  actions?: ReactNode;
  children: ReactNode;
};

/** A titled region of the console. The title is a real heading, so screen readers can jump between panels. */
export function Panel({ title, meta, actions, children }: Props) {
  return (
    <section className={styles.panel} aria-label={title}>
      <header className={styles.header}>
        <h2 className={styles.title}>{title}</h2>
        <div className={styles.meta}>{meta}</div>
        {actions}
      </header>
      {children}
    </section>
  );
}
