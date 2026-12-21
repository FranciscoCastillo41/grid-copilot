import { useSyncExternalStore } from 'react';
import { getPreferences, subscribePreferences } from '@/lib/preferences';

export const usePreferences = () => useSyncExternalStore(subscribePreferences, getPreferences);
