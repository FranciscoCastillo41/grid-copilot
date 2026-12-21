import type { ComponentProps } from 'react';
import styles from './TextArea.module.css';

type Props = Omit<ComponentProps<'textarea'>, 'className'> & { label: string };

/** Several lines of text under their own label. */
export function TextArea({ label, ...rest }: Props) {
  return (
    <label className={styles.field}>
      {label}
      <textarea className={styles.text} {...rest} />
    </label>
  );
}
