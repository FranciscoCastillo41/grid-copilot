import { CHECKS, type Section, signature } from '@/lib/handover';
import { timeIn } from '@/lib/time';
import { TextArea } from '@/ui/TextArea';
import { useNow } from '@/ui/useNow';
import styles from './Handover.module.css';
import { TakeAway } from './TakeAway';
import { useDraft } from './useDraft';

type Props = { sections: readonly Section[]; operator: string };

/** What the outgoing operator adds: notes, the ticks, and a copy to leave behind. */
export function Outgoing({ sections, operator }: Props) {
  const { draft, done, cleared, setNotes, setDone, clear, undo } = useDraft(operator);
  const now = useNow();
  const own = timeIn(null);
  return (
    <>
      <div>
        <div className={styles.onScreen}>
          <TextArea
            label="Notes for the next shift"
            value={draft.notes}
            onChange={(event) => setNotes(event.target.value)}
            rows={5}
          />
        </div>
        <div className={styles.onPaper}>
          <h3 className={styles.heading}>Notes for the next shift</h3>
          <p className={styles.notes}>{draft.notes.trim() || 'None.'}</p>
        </div>
        {draft.notes === '' ? null : (
          <p className={styles.quiet}>
            Written by {draft.by || 'the control room'}, {own.dateTime(draft.at)}
          </p>
        )}
      </div>
      <fieldset className={styles.checks}>
        <legend className={styles.heading}>Before you leave</legend>
        {CHECKS.map((check, i) => (
          <label key={check} className={styles.check}>
            <input
              type="checkbox"
              checked={done.has(i)}
              onChange={(event) => setDone(i, event.target.checked)}
            />
            {check}
          </label>
        ))}
      </fieldset>
      <p className={styles.onPaper}>{signature(operator, now)}</p>
      <TakeAway
        sections={sections}
        operator={operator}
        notes={draft.notes}
        done={done}
        onClear={draft.notes === '' && done.size === 0 ? null : clear}
        onUndo={cleared ? undo : null}
      />
    </>
  );
}
