import { Button } from './Button';
import styles from './Failure.module.css';

type Props = { title: string; error: unknown; onRetry: () => void };

const requestId = (error: unknown): string | null =>
  error instanceof Error && 'requestId' in error && typeof error.requestId === 'string'
    ? error.requestId
    : null;

/** What failed, why, the id to quote, and Retry. */
export function Failure({ title, error, onRetry }: Props) {
  const id = requestId(error);
  return (
    <div className={styles.failure} role="alert">
      <p className={styles.title}>{title}</p>
      <p className={styles.reason}>{error instanceof Error ? error.message : 'Unknown error'}</p>
      {id ? (
        <p className={styles.id}>
          Request <code>{id.slice(0, 12)}</code>
        </p>
      ) : null}
      <Button onClick={onRetry}>Retry</Button>
    </div>
  );
}
