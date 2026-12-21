import { shortcuts } from '@/lib/shortcuts';
import { Button } from '@/ui/Button';
import { Popup } from '@/ui/Popup';
import { MessageDraft } from './MessageDraft';

type Props = {
  kind: 'fieldMessage' | 'securityPack';
  label: string;
  text: string;
  draftName: string;
  open: boolean;
  onOpenChange: (open: boolean) => void;
};

/** A finished message to read out or paste. The console never sends anything: a person does. */
export function MessagePopup({ kind, label, text, draftName, open, onOpenChange }: Props) {
  return (
    <Popup
      label={label}
      open={open}
      onOpenChange={onOpenChange}
      trigger={<Button shortcut={shortcuts[kind].keys}>{label}</Button>}
    >
      <MessageDraft label={label} text={text} name={draftName} />
    </Popup>
  );
}
