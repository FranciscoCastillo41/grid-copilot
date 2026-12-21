import * as Popover from '@radix-ui/react-popover';
import { setPreferences } from '@/lib/preferences';
import { Button } from '@/ui/Button';
import styles from './OperatorField.module.css';

type Props = {
  operator: string;
  folded: boolean;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** Called with the name just saved, so an acknowledgement that was waiting for it can go. */
  onSaved: (operator: string) => void;
};

/** Who is at the console. Every acknowledgement carries this name in the incident log. */
export function OperatorField({ operator, folded, open, onOpenChange, onSaved }: Props) {
  const save = (form: FormData) => {
    const name = String(form.get('operator') ?? '').trim();
    if (name === '') return;
    setPreferences({ operator: name });
    onSaved(name);
    onOpenChange(false);
  };
  return (
    <Popover.Root open={open} onOpenChange={onOpenChange}>
      <Popover.Trigger
        className={`${styles.trigger} ${folded ? styles.folded : ''}`}
        title="Who is at the console"
      >
        <span className="visually-hidden">Operator:</span>
        <span className={styles.initial} aria-hidden="true">
          {operator.slice(0, 1).toUpperCase() || '?'}
        </span>
        <span className={folded ? 'visually-hidden' : styles.name}>{operator || 'Set your name'}</span>
      </Popover.Trigger>
      <Popover.Portal>
        <Popover.Content side="top" align="start" className={styles.popover} aria-label="Operator">
          <form action={save} className={styles.form}>
            <label htmlFor="operator">Your name</label>
            <input id="operator" name="operator" defaultValue={operator} maxLength={100} required />
            <p className={styles.hint}>It is recorded with every alarm you acknowledge.</p>
            <Button submit>Save</Button>
          </form>
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  );
}
