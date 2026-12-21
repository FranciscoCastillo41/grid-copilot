import * as Popover from '@radix-ui/react-popover';
import { type KeyboardEventHandler, type ReactElement, type ReactNode, useRef } from 'react';
import styles from './Popup.module.css';

type Props = {
  /** Read to screen readers as the popup's name. */
  label: string;
  trigger: ReactElement;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onKeyDown?: KeyboardEventHandler;
  children: ReactNode;
};

/** A small form beside the button that opens it. Not modal: the alarm feed stays readable and live. */
export function Popup({ label, trigger, open, onOpenChange, onKeyDown, children }: Props) {
  const returnTo = useRef<Element | null>(null);
  return (
    <Popover.Root open={open} onOpenChange={onOpenChange}>
      <Popover.Trigger asChild>{trigger}</Popover.Trigger>
      <Popover.Portal>
        <Popover.Content
          className={styles.popup}
          align="start"
          sideOffset={4}
          collisionPadding={8}
          aria-label={label}
          onOpenAutoFocus={() => {
            returnTo.current = document.activeElement;
          }}
          // Back to where the shortcut was pressed, not to the button: Enter there would open the popup again. Nothing
          // to give back if something else, like the question who is on shift, has taken the focus since.
          onCloseAutoFocus={(event) => {
            event.preventDefault();
            const idle = document.activeElement === null || document.activeElement === document.body;
            if (idle && returnTo.current instanceof HTMLElement)
              returnTo.current.focus({ preventScroll: true });
          }}
          {...(onKeyDown ? { onKeyDown } : {})}
        >
          {children}
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  );
}
