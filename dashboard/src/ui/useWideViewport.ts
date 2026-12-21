import { useSyncExternalStore } from 'react';
import { density } from '@/gen/tokens';

const wide = window.matchMedia(`(width >= ${density['viewport.wide']}px)`);

function subscribe(listener: () => void): () => void {
  wide.addEventListener('change', listener);
  return () => wide.removeEventListener('change', listener);
}

/** Whether there is room for the sidebar's labels (density.viewport.wide). */
export const useWideViewport = (): boolean => useSyncExternalStore(subscribe, () => wide.matches);
