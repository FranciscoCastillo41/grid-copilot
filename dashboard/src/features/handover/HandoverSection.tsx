import type { Line, Section } from '@/lib/handover';
import { AlarmGlyph } from '@/ui/AlarmGlyph';
import { Button } from '@/ui/Button';
import styles from './Handover.module.css';

type Props = Section & { onSelect: (incident: string) => void; onRetry: () => void };

function Words({ mark, word, subject, meaning, detail }: Line) {
  return (
    <>
      <AlarmGlyph {...mark} />
      <span>
        <span className={styles.what}>
          <span className={styles.word}>{word}</span>{' '}
          {'tag' in subject ? <span className={styles.tag}>{subject.tag}</span> : subject.name} {meaning}
        </span>
        <span className={styles.detail}>{detail}</span>
      </span>
    </>
  );
}

/** One part of the handover: its heading, and a line for each thing in it. */
export function HandoverSection({ title, lines, empty, caveat, failed, onSelect, onRetry }: Props) {
  return (
    <section>
      <h3 className={styles.heading}>
        {title} {lines.length > 0 ? <span className={styles.count}>{lines.length}</span> : null}
      </h3>
      {lines.length === 0 ? (
        <p className={styles.quiet}>{empty}</p>
      ) : (
        <ul className={styles.list}>
          {lines.map((line) => (
            <li key={line.key}>
              {line.incident === null ? (
                <div className={styles.line}>
                  <Words {...line} />
                </div>
              ) : (
                <button
                  type="button"
                  className={`${styles.line} ${styles.link}`}
                  onClick={() => line.incident && onSelect(line.incident)}
                >
                  <Words {...line} />
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
      {caveat ? <p className={styles.quiet}>{caveat}</p> : null}
      {failed ? (
        <div className={styles.onScreen}>
          <Button onClick={onRetry}>Read again</Button>
        </div>
      ) : null}
    </section>
  );
}
