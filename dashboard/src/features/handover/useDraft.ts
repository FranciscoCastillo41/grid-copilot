import { useState } from 'react';
import { keepDraft, readDraft } from '@/lib/drafts';
import { useNowSelect } from '@/ui/useNow';

/** What the outgoing operator added, who wrote it last and when. */
type Draft = { notes: string; checks: readonly number[]; by: string; at: number };

const NAME = 'handover';
const EMPTY: Draft = { notes: '', checks: [], by: '', at: 0 };
/** Going through a handover takes minutes: a tick from longer ago is about another one. */
const TICKS_HOLD_MS = 3_600_000;

function load(): Draft {
  try {
    const kept: unknown = JSON.parse(readDraft(NAME) ?? 'null');
    if (typeof kept !== 'object' || kept === null) return EMPTY;
    const { notes, checks, by, at } = { ...EMPTY, ...kept };
    return typeof notes === 'string' &&
      Array.isArray(checks) &&
      typeof by === 'string' &&
      typeof at === 'number'
      ? { notes, checks, by, at }
      : EMPTY;
  } catch {
    return EMPTY;
  }
}

/**
 * The service has nowhere to store what the operator adds, so it stays in this tab. The tab may outlive the shift: ticks
 * count only for whoever set them, and not for long.
 */
export function useDraft(operator: string) {
  const [draft, setDraft] = useState(load);
  const [cleared, setCleared] = useState<Draft | null>(null);
  const recent = useNowSelect((now) => now - draft.at < TICKS_HOLD_MS);
  const holds = recent && draft.by === operator;
  const checks = holds ? draft.checks : [];
  const keep = (next: Draft) => {
    setDraft(next);
    keepDraft(NAME, JSON.stringify(next));
  };
  const change = (to: Partial<Draft>) => {
    setCleared(null);
    keep({ notes: draft.notes, checks, by: operator, at: Date.now(), ...to });
  };
  return {
    draft,
    done: new Set(checks),
    cleared: cleared !== null,
    setNotes: (notes: string) => change({ notes }),
    setDone: (index: number, checked: boolean) =>
      change({ checks: [...checks.filter((i) => i !== index), ...(checked ? [index] : [])] }),
    clear: () => {
      setCleared(draft);
      keep(EMPTY);
    },
    undo: () => {
      if (cleared) keep(cleared);
      setCleared(null);
    },
  };
}
