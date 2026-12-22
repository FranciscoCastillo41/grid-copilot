import { useNavigate, useSearch } from '@tanstack/react-router';
import type { SectionKey } from '@/lib/feed';
import type { SpanKey, TagWindow } from '@/lib/tagWindow';

/** What the URL holds: the selected alarm, what the feed is narrowed to, and the tag looked at with its window. */
export type Search = {
  incident?: string;
  q?: string;
  view?: SectionKey;
  plant?: string;
  /** Plant and tag, as in "hai-01/P1_FT03". */
  tag?: string;
  span?: SpanKey;
  until?: number;
};

const withoutTag = ({ tag: _, span: __, until: ___, ...rest }: Search): Search => rest;

/** Where the operator is, read from the URL, and the ways to go somewhere else. */
export function usePlace() {
  const search = useSearch({ strict: false });
  const { incident, q = '', view = null, plant = null } = search;
  const slash = search.tag?.lastIndexOf('/') ?? -1;
  const navigate = useNavigate({ from: '/' });

  const select = (id: string | null) =>
    navigate({
      search: (at: Search) => {
        const { incident: _, ...rest } = withoutTag(at);
        return id === null ? rest : { ...rest, incident: id };
      },
      replace: true,
    });
  /** Narrows the feed to one view or plant, or to nothing; the selected alarm and the open tag stay. */
  const narrow = (to: Pick<Search, 'view' | 'plant'>) =>
    navigate({
      search: ({ q: _, view: __, plant: ___, ...rest }: Search) => ({ ...rest, ...to }),
    });
  const setFilter = (text: string) =>
    navigate({
      search: ({ q: _, ...rest }: Search) => (text === '' ? rest : { ...rest, q: text }),
      replace: true,
    });
  const openTag = (plantId: string, tag: string) =>
    navigate({ search: (at: Search) => ({ ...withoutTag(at), tag: `${plantId}/${tag}` }) });
  const closeTag = () => navigate({ search: withoutTag });
  const setWindow = ({ span, until }: TagWindow) =>
    navigate({
      search: ({ until: _, ...rest }: Search) => ({ ...rest, span, ...(until === null ? {} : { until }) }),
      replace: true,
    });
  const window: TagWindow = { span: search.span ?? '1h', until: search.until ?? null };
  return {
    selected: incident ?? null,
    filter: q,
    view,
    plant,
    /** The tag looked at, or null. */
    tag:
      search.tag && slash > 0
        ? { plant: search.tag.slice(0, slash), name: search.tag.slice(slash + 1) }
        : null,
    window,
    select,
    narrow,
    setFilter,
    openTag,
    closeTag,
    setWindow,
  };
}
