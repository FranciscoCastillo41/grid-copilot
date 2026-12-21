import type { ComponentProps } from 'react';
import styles from './Button.module.css';
import { Kbd } from './Kbd';

type Props = Omit<ComponentProps<'button'>, 'className' | 'type'> & {
  /** Shown beside the label, so the key is learnt by using the button. */
  shortcut?: string;
  quiet?: boolean;
  submit?: boolean;
};

export function Button({ shortcut, quiet = false, submit = false, children, ...rest }: Props) {
  return (
    <button
      type={submit ? 'submit' : 'button'}
      className={`${styles.button} ${quiet ? styles.quiet : ''}`}
      {...rest}
    >
      {children}
      {shortcut ? <Kbd keys={shortcut} /> : null}
    </button>
  );
}
