import { useRef, useState } from 'react';
import { type IncidentAction, useIncidentAction } from '@/api/actions';

/** Recording an action, with a stop to ask who is at the console when nobody has said yet. */
export function useRecord(operator: string) {
  const { mutate } = useIncidentAction();
  const waiting = useRef<((operator: string) => IncidentAction) | null>(null);
  const [askingName, setAskingName] = useState(false);

  const record = (action: (operator: string) => IncidentAction) => {
    if (operator !== '') return mutate(action(operator));
    waiting.current = action;
    setAskingName(true);
  };
  const onNameOpenChange = (open: boolean) => {
    setAskingName(open);
    // Closed without a name: that action was given up, and must not go out later by surprise.
    if (!open) waiting.current = null;
  };
  const onNameSaved = (name: string) => {
    if (waiting.current) mutate(waiting.current(name));
  };
  return { record, askingName, onNameOpenChange, onNameSaved };
}
