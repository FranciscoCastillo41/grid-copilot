import { useRef, useState } from 'react';
import { keepDraft, readDraft } from '@/lib/drafts';
import { Button } from '@/ui/Button';
import { TextArea } from '@/ui/TextArea';
import styles from './MessageDraft.module.css';

type Props = {
  label: string;
  text: string;
  /** Where the operator's own version of it is kept. */
  name: string;
};

/** The message, with a way to take it elsewhere. It follows the facts until the operator edits it, then it is theirs. */
export function MessageDraft({ label, text, name }: Props) {
  const [edited, setEdited] = useState(() => readDraft(name));
  const draft = edited ?? text;
  const [result, setResult] = useState('');
  const field = useRef<HTMLTextAreaElement>(null);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(draft);
      setResult('Copied');
    } catch {
      field.current?.select();
      setResult('The browser refused. The text is selected: copy it from there.');
    }
  };
  return (
    <div className={styles.draft}>
      <TextArea
        ref={field}
        label={`${label}, not sent`}
        value={draft}
        onChange={(event) => {
          setEdited(event.target.value);
          keepDraft(name, event.target.value);
        }}
        rows={16}
      />
      <div className={styles.actions}>
        <Button onClick={copy}>Copy</Button>
        <span role="status">{result}</span>
      </div>
    </div>
  );
}
