import { useRef, useState } from 'react';
import { useAcknowledge } from '@/api/actions';
import type { components } from '@/gen/alerts-api';

type Incident = components['schemas']['Incident'];

/** Acknowledging, with a stop to ask who is at the console when nobody has said yet. */
export function useAckFlow(operator: string) {
  const acknowledge = useAcknowledge();
  const waiting = useRef<Incident | null>(null);
  const [askingName, setAskingName] = useState(false);

  const ack = (incident: Incident | undefined) => {
    if (incident?.status !== 'open') return;
    if (operator !== '') return acknowledge.mutate({ incident, operator });
    waiting.current = incident;
    setAskingName(true);
  };
  const onNameOpenChange = (open: boolean) => {
    setAskingName(open);
    // Closed without a name: that acknowledgement was given up, and must not go out later by surprise.
    if (!open) waiting.current = null;
  };
  const onNameSaved = (name: string) => {
    if (waiting.current) acknowledge.mutate({ incident: waiting.current, operator: name });
  };
  return { ack, askingName, onNameOpenChange, onNameSaved };
}
