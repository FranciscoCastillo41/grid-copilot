import { useState } from 'react';
import type { components } from '@/gen/alerts-api';
import { isVerdict, verdicts } from '@/lib/describe';
import { keepDraft, readDraft } from '@/lib/drafts';
import { shortcuts } from '@/lib/shortcuts';
import { Button } from '@/ui/Button';
import { Popup } from '@/ui/Popup';
import { TextArea } from '@/ui/TextArea';
import styles from './IncidentActions.module.css';

type Schemas = components['schemas'];
type Props = {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** The log entry drafted from the incident's facts. */
  draft: string;
  /** Where the operator's own version of it is kept. */
  draftName: string;
  verdict: Schemas['Incident']['verdict'];
  onResolve: (body: Omit<Schemas['AckRequest'], 'operator'>) => void;
};

/** alerts_api.v1's limit for a note. */
const NOTE_MAX = 2000;

/** Closes a cleared incident with a log entry that is already written, so the operator edits instead of typing. */
export function ResolvePopup({ open, onOpenChange, draft, draftName, verdict: current, onResolve }: Props) {
  // It follows the facts until the operator edits it, then it is theirs.
  const [edited, setEdited] = useState(() => readDraft(draftName));
  const save = (form: FormData) => {
    const note = String(form.get('note') ?? '').trim();
    const verdict = form.get('verdict');
    onOpenChange(false);
    onResolve({ ...(note === '' ? {} : { note }), ...(isVerdict(verdict) ? { verdict } : {}) });
  };
  return (
    <Popup
      label="Resolve"
      open={open}
      onOpenChange={onOpenChange}
      trigger={<Button shortcut={shortcuts.resolve.keys}>Resolve</Button>}
    >
      <form action={save} className={styles.form}>
        <TextArea
          label="Log entry"
          name="note"
          value={edited ?? draft}
          onChange={(event) => {
            setEdited(event.target.value);
            keepDraft(draftName, event.target.value);
          }}
          rows={5}
          maxLength={NOTE_MAX}
          onKeyDown={(event) => {
            if (event.key === 'Enter' && (event.metaKey || event.ctrlKey)) {
              event.currentTarget.form?.requestSubmit();
            }
          }}
        />
        <fieldset className={styles.verdicts}>
          <legend>Verdict</legend>
          {Object.entries(verdicts).map(([value, label]) => (
            <label key={value}>
              <input type="radio" name="verdict" value={value} defaultChecked={value === current} /> {label}
            </label>
          ))}
        </fieldset>
        <Button submit shortcut="mod+enter">
          Resolve
        </Button>
      </form>
    </Popup>
  );
}
