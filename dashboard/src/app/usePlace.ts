import { useNavigate, useSearch } from '@tanstack/react-router';
import type { SectionKey } from '@/lib/feed';

/** What the URL holds: the selected alarm and what the feed is narrowed to. */
export type Search = { incident?: string; q?: string; view?: SectionKey; plant?: string };

/** Where the operator is, read from the URL, and the ways to go somewhere else. */
export function usePlace() {
  const { incident, q = '', view = null, plant = null } = useSearch({ strict: false });
  const navigate = useNavigate({ from: '/' });

  const select = (id: string | null) =>
    navigate({
      search: ({ incident: _, ...rest }: Search) => (id === null ? rest : { ...rest, incident: id }),
      replace: true,
    });
  /** Narrows the feed to one view or plant, or to nothing; the selected alarm stays. */
  const narrow = (to: Pick<Search, 'view' | 'plant'>) =>
    navigate({
      search: ({ incident: at }: Search) => ({ ...(at === undefined ? {} : { incident: at }), ...to }),
    });
  const setFilter = (text: string) =>
    navigate({
      search: ({ q: _, ...rest }: Search) => (text === '' ? rest : { ...rest, q: text }),
      replace: true,
    });
  return { selected: incident ?? null, filter: q, view, plant, select, narrow, setFilter };
}
