import { type ReactNode, useState } from 'react';
import { PaneBoundary } from '@/ui/PaneBoundary';
import styles from './Front.module.css';

type Props = { name: string; children: ReactNode };

/** Something shown in place of the alarm and the copilot. The feed stays. */
export function Front({ name, children }: Props) {
  // Once it has slid in it stays put: coming back to it is instant.
  const [arriving, setArriving] = useState(true);
  return (
    <div
      className={arriving ? styles.arriving : undefined}
      onAnimationEnd={(event) => event.target === event.currentTarget && setArriving(false)}
    >
      <PaneBoundary name={name}>{children}</PaneBoundary>
    </div>
  );
}
