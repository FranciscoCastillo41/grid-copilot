import * as Dialog from '@radix-ui/react-dialog';
import { type Shortcut, shortcuts } from '@/lib/shortcuts';
import { Button } from '@/ui/Button';
import { Kbd } from '@/ui/Kbd';
import styles from './KeyboardHelp.module.css';

type Props = {
  onClose: () => void;
  /** Puts the focus back where it was before the sheet opened. */
  returnFocus: () => void;
};

const byGroup = Map.groupBy(Object.values(shortcuts), (shortcut: Shortcut) => shortcut.group);

/** Every shortcut on one sheet, from the same registry the keymap uses. Mounted only while open. */
export function KeyboardHelp({ onClose, returnFocus }: Props) {
  return (
    <Dialog.Root open onOpenChange={onClose}>
      <Dialog.Portal>
        <Dialog.Overlay className={styles.scrim} />
        <Dialog.Content
          className={styles.sheet}
          aria-describedby={undefined}
          onCloseAutoFocus={(event) => {
            event.preventDefault();
            returnFocus();
          }}
        >
          <header className={styles.header}>
            <Dialog.Title className={styles.title}>Keyboard shortcuts</Dialog.Title>
            <Dialog.Close asChild>
              <Button shortcut="escape">Close</Button>
            </Dialog.Close>
          </header>
          {[...byGroup].map(([group, entries]) => (
            <section key={group}>
              <h3 className={styles.group}>{group}</h3>
              <dl className={styles.list}>
                {entries.map(({ keys, label }) => (
                  <div key={keys} className={styles.entry}>
                    <dt>{label}</dt>
                    <dd>
                      <Kbd keys={keys} />
                    </dd>
                  </div>
                ))}
              </dl>
            </section>
          ))}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
