import { useNavigate, useSearch } from '@tanstack/react-router';
import type { SectionKey } from '@/lib/feed';
import { isProcessKey, type ProcessKey } from '@/lib/incidents';
import type { SpanKey, TagWindow } from '@/lib/tagWindow';

/** What the URL holds: the selected alarm, what the feed is narrowed to, and the diagram or tag looked at. */
export type Search = {
  incident?: string;
  q?: string;
  view?: SectionKey;
  plant?: string;
  /** Plant and tag, as in "hai-01/P1_FT03". */
  tag?: string;
  span?: SpanKey;
  until?: number;
  /** Plant and process, as in "hai-01/P1". */
  diagram?: string;
};

const withoutTag = ({ tag: _, span: __, until: ___, ...rest }: Search): Search => rest;
/** Only the alarm left. */
const withoutFront = ({ diagram: _, ...rest }: Search): Search => withoutTag(rest);

/** "hai-01/P1" is the plant, then what is looked at in it. */
function split(value: string | undefined): [plant: string, name: string] | null {
  const slash = value?.lastIndexOf('/') ?? -1;
  return value && slash > 0 ? [value.slice(0, slash), value.slice(slash + 1)] : null;
}

/** Where the operator is, read from the URL, and the ways to go somewhere else. */
export function usePlace() {
  const search = useSearch({ strict: false });
  const { incident, q = '', view = null, plant = null } = search;
  const tag = split(search.tag);
  const diagram = split(search.diagram);
  const navigate = useNavigate({ from: '/' });

  const select = (id: string | null) =>
    navigate({
      search: (at: Search) => {
        const { incident: _, ...rest } = withoutFront(at);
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
  const openTag = (plantId: string, name: string) =>
    navigate({ search: (at: Search) => ({ ...withoutTag(at), tag: `${plantId}/${name}` }) });
  const closeTag = () => navigate({ search: withoutTag });
  /** From one process to the next it replaces, so that Back leaves the diagram. */
  const openDiagram = (plantId: string, process: ProcessKey) =>
    navigate({
      search: (at: Search) => ({ ...withoutTag(at), diagram: `${plantId}/${process}` }),
      replace: search.diagram !== undefined && search.tag === undefined,
    });
  const closeDiagram = () => navigate({ search: withoutFront });
  const setWindow = ({ span, until }: TagWindow) =>
    navigate({
      search: ({ until: _, ...rest }: Search) => ({ ...rest, span, ...(until === null ? {} : { until }) }),
      replace: true,
    });
  const window: TagWindow = { span: search.span ?? '1h', until: search.until ?? null };
  const drawn = diagram && isProcessKey(diagram[1]) ? { plant: diagram[0], process: diagram[1] } : null;
  return {
    selected: incident ?? null,
    filter: q,
    view,
    plant,
    /** The tag looked at, or null. */
    tag: tag && { plant: tag[0], name: tag[1] },
    /** The process diagram looked at, or behind the tag, or null. */
    diagram: drawn,
    /** Whether either is shown in place of the alarm. */
    front: tag !== null || drawn !== null,
    window,
    select,
    narrow,
    setFilter,
    openTag,
    closeTag,
    openDiagram,
    closeDiagram,
    setWindow,
  };
}
