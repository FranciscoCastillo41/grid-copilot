import { requestIdOf } from '@/lib/errors';
import { Button } from './Button';
import styles from './Failure.module.css';

type Props = {
  title: string;
  error: unknown;
  onRetry: () => void /** What the button says. */;
  action?: string;
};

/** What failed, why, the id to quote, and what to do about it. */
export function Failure({ title, error, onRetry, action = 'Retry' }: Props) {
  const id = requestIdOf(error);
  return (
    <div className={styles.failure} role="alert">
      <p className={styles.title}>{title}</p>
      <p className={styles.reason}>{error instanceof Error ? error.message : 'Unknown error'}</p>
      {id ? (
        <p className={styles.id}>
          Request <code>{id}</code>
        </p>
      ) : null}
      <Button onClick={onRetry}>{action}</Button>
    </div>
  );
}
