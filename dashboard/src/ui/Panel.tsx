import type { ReactNode, Ref } from 'react';
import styles from './Panel.module.css';

type Props = {
  title: string;
  /** Lets a shortcut move the focus here. */
  titleRef?: Ref<HTMLHeadingElement>;
  /** Beside the title: counts, freshness. */
  meta?: ReactNode;
  children: ReactNode;
};

/** A titled region of the console. The title is a real heading, so screen readers can jump between panels. */
export function Panel({ title, titleRef, meta, children }: Props) {
  return (
    <section className={styles.panel} aria-label={title}>
      <header className={styles.header}>
        <h2 className={styles.title} {...(titleRef ? { ref: titleRef, tabIndex: -1 } : {})}>
          {title}
        </h2>
        <div className={styles.meta}>{meta}</div>
      </header>
      {children}
    </section>
  );
}
