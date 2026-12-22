import { useState } from 'react';
import { handoverText, type Section } from '@/lib/handover';
import { Button } from '@/ui/Button';
import { TextArea } from '@/ui/TextArea';
import styles from './Handover.module.css';

type Props = {
  sections: readonly Section[];
  operator: string;
  notes: string;
  done: ReadonlySet<number>;
  /** Null when there is nothing to clear. */
  onClear: (() => void) | null;
  /** Null when nothing was cleared, or something was written since. */
  onUndo: (() => void) | null;
};

/** The ways out of this console: copied or on paper. Nothing is sent or stored for the operator. */
export function TakeAway({ sections, operator, notes, done, onClear, onUndo }: Props) {
  /** What was copied, or offered for copying by hand, and the page it was made from. */
  const [taken, setTaken] = useState<{ page: string; byHand: string | null } | null>(null);
  // A page that lists or says something else by now has not been copied.
  const page = JSON.stringify([
    operator,
    notes,
    [...done],
    sections.map(({ lines, caveat }) => [caveat, lines.map(({ key }) => key)]),
  ]);
  const current = taken?.page === page ? taken : null;
  const copy = async () => {
    const text = handoverText({ sections, operator, notes, done, now: Date.now() });
    try {
      await navigator.clipboard.writeText(text);
      setTaken({ page, byHand: null });
    } catch {
      setTaken({ page, byHand: text });
    }
  };
  return (
    <div className={`${styles.away} ${styles.onScreen}`}>
      <div className={styles.actions}>
        <Button onClick={copy}>Copy</Button>
        <Button onClick={() => window.print()}>Print</Button>
        {onClear ? (
          <Button quiet onClick={onClear}>
            Clear notes and ticks
          </Button>
        ) : null}
        {onUndo ? (
          <Button quiet onClick={onUndo}>
            Undo clear
          </Button>
        ) : null}
        <span role="status">{current && current.byHand === null ? 'Copied' : ''}</span>
      </div>
      <p className={styles.quiet}>
        Your notes stay in this browser tab. The next shift sees them only if you copy or print this page.
      </p>
      {current?.byHand ? (
        <TextArea
          label="The browser refused to copy. Copy it from here:"
          value={current.byHand}
          readOnly
          rows={12}
          onFocus={(event) => event.target.select()}
        />
      ) : null}
    </div>
  );
}
