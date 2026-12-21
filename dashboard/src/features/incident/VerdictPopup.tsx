import type { components } from '@/gen/alerts-api';
import { type Verdict, verdicts } from '@/lib/describe';
import { shortcuts } from '@/lib/shortcuts';
import { Button } from '@/ui/Button';
import { Popup } from '@/ui/Popup';
import styles from './IncidentActions.module.css';

type Props = {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  current: components['schemas']['Incident']['verdict'];
  onVerdict: (verdict: Verdict) => void;
};

const CHOICES = [
  ['1', 'real'],
  ['2', 'false_alarm'],
  ['3', 'unsure'],
] as const;

/** Was it a real alarm? One key to answer, and the answer can be changed later. */
export function VerdictPopup({ open, onOpenChange, current, onVerdict }: Props) {
  const choose = (verdict: Verdict) => {
    onOpenChange(false);
    onVerdict(verdict);
  };
  return (
    <Popup
      label="Verdict"
      open={open}
      onOpenChange={onOpenChange}
      onKeyDown={(event) => {
        // ⌘1 switches browser tabs, and a held key must not answer twice.
        if (event.metaKey || event.ctrlKey || event.altKey || event.repeat) return;
        const choice = CHOICES.find(([digit]) => digit === event.key);
        if (!choice) return;
        event.preventDefault();
        choose(choice[1]);
      }}
      trigger={<Button shortcut={shortcuts.verdict.keys}>Verdict</Button>}
    >
      <p className={styles.question}>
        {current === undefined ? 'What was this alarm?' : `Now: ${verdicts[current]}. Change it to:`}
      </p>
      <div className={styles.choices}>
        {CHOICES.map(([digit, verdict]) => (
          <Button key={verdict} shortcut={digit} onClick={() => choose(verdict)}>
            {verdicts[verdict]}
          </Button>
        ))}
      </div>
    </Popup>
  );
}
