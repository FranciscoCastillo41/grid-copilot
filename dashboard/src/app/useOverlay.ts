import { useRef, useState } from 'react';

type Overlay = 'palette' | 'help';

/** The full-screen overlays: which one is open, and what had the focus before it, to give it back. */
export function useOverlay() {
  const [overlay, setOverlay] = useState<Overlay | null>(null);
  const returnTo = useRef<Element | null>(null);

  const show = (next: Overlay) => {
    returnTo.current = document.activeElement;
    setOverlay(next);
  };
  const overlayProps = {
    onClose: () => setOverlay(null),
    returnFocus: () => {
      if (returnTo.current instanceof HTMLElement) returnTo.current.focus({ preventScroll: true });
    },
  };
  return { overlay, show, overlayProps };
}
