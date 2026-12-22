import type { ComponentProps } from 'react';
import styles from './LinkButton.module.css';

type Props = Omit<ComponentProps<'button'>, 'className' | 'type'> & {
  /** For tag names. */
  mono?: boolean;
};

/** Words that lead somewhere: a tag's own view, a plant's diagram. */
export function LinkButton({ mono = false, ...rest }: Props) {
  return <button type="button" className={`${styles.link} ${mono ? styles.mono : ''}`} {...rest} />;
}
