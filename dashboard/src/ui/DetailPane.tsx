import { type ReactNode, useEffect, useLayoutEffect, useRef } from 'react';
import { shortcuts } from '@/lib/shortcuts';
import { Button } from './Button';
import styles from './DetailPane.module.css';

type Props = {
  /** The region's name for screen readers: "Tag". */
  label: string;
  title: ReactNode;
  /** Under the title: plant, process. */
  meta: ReactNode;
  /** Said above everything else when what follows may be out of date. */
  warning: ReactNode;
  /** Where closing leads. */
  back: string;
  onClose: () => void;
  children: ReactNode;
};

/** A page in place of the alarm. It takes the focus when it opens and gives it back when it closes. */
export function DetailPane({ label, title, meta, warning, back, onClose, children }: Props) {
  const heading = useRef<HTMLHeadingElement>(null);
  const opener = useRef<Element | null>(null);
  // Before the browser takes the focus from what this pane has just hidden.
  useLayoutEffect(() => {
    opener.current ??= document.activeElement;
  }, []);
  const opened = useRef(false);
  useEffect(() => {
    const own = heading.current;
    // Coming back to it from what was opened in front, the focus stays where that put it, if anywhere.
    if (!opened.current || document.activeElement === document.body) own?.focus();
    opened.current = true;
    return () => {
      // Hidden behind something else, not closed.
      if (own?.isConnected) return;
      // Back to what opened it, unless the operator has already gone somewhere else.
      if (document.activeElement === document.body && opener.current instanceof HTMLElement) {
        opener.current.focus({ preventScroll: true });
      }
    };
  }, []);
  return (
    <section className={styles.view} aria-label={label}>
      <header className={styles.header}>
        <div className={styles.titles}>
          <h2 className={styles.title} ref={heading} tabIndex={-1}>
            {title}
          </h2>
          <p className={styles.meta}>{meta}</p>
        </div>
        <Button shortcut={shortcuts.close.keys} onClick={onClose}>
          {back}
        </Button>
      </header>
      {warning}
      <div className={styles.body}>{children}</div>
    </section>
  );
}
