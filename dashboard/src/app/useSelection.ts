import { useQueryClient } from '@tanstack/react-query';
import { useRef } from 'react';
import { incidentQuery } from '@/api/incidents';
import { type FeedRow, moveSelection, nextNew, rowIncident } from '@/lib/feed';

type Options = {
  rows: readonly FeedRow[];
  selected: string | null;
  /** Something else is shown in front of the selected alarm: moving to it is a move too. */
  behind: boolean;
  select: (id: string) => void;
};

/** Moving through the feed from the keyboard. */
export function useSelection({ rows, selected, behind, select }: Options) {
  const client = useQueryClient();
  /** Set when a move should take the focus along; the feed clears it. */
  const followFocus = useRef(false);

  const move = (id: string | null) => {
    if (id === null || (id === selected && !behind)) return;
    followFocus.current = true;
    select(id);
  };
  const step = (by: 1 | -1) => {
    const next = moveSelection(rows, selected, by);
    move(next);
    // The one after it is the likeliest next stop: read now, it opens without a wait.
    const beyond = next === null ? null : moveSelection(rows, next, by);
    if (beyond !== null) void client.prefetchQuery(incidentQuery(beyond));
  };
  const selectedGroup = () => {
    const row = rows.find((each) => each.type === 'group' && rowIncident(each)?.id === selected);
    return row?.type === 'group' ? row : null;
  };
  return { followFocus, step, toNextNew: () => move(nextNew(rows, selected)), selectedGroup };
}
