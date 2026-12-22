import type { RefObject } from 'react';
import type { IncidentAction } from '@/api/actions';
import type { Message } from '@/features/copilot/CopilotPane';
import type { components } from '@/gen/alerts-api';
import { topTag } from '@/lib/incidents';
import { setPreferences } from '@/lib/preferences';
import type { Command } from '@/lib/shortcuts';
import type { TagWindow } from '@/lib/tagWindow';

export type PopupName = 'verdict' | 'resolve' | Message;
type Options = {
  incident: components['schemas']['Incident'] | undefined;
  unavailable: ReadonlySet<Command>;
  folded: boolean;
  headings: Record<'incident' | 'trend' | 'copilot', RefObject<HTMLElement | null>>;
  filterInput: RefObject<HTMLInputElement | null>;
  step: (by: 1 | -1) => void;
  toNextNew: () => void;
  onOpen: () => void;
  onTopTag: () => void;
  onDiagram: () => void;
  /** Moves the open tag's trend. */
  onMove: (direction: 1 | -1) => void;
  onWindow: (window: Partial<TagWindow>) => void;
  /** Esc: closes what is in front: the tag, the diagram or handover, then the alarm. */
  onClose: () => void;
  onDeselect: () => void;
  onHandover: () => void;
  onShowAll: () => void;
  onRecord: (action: (operator: string) => IncidentAction) => void;
  onPopup: (popup: PopupName) => void;
  onOverlay: (overlay: 'palette' | 'help') => void;
};

/** The commands that have nothing to act on now. */
export function unavailableCommands(
  incident: Options['incident'],
  tagOpen: boolean,
  /** Whether there is a diagram to go to. */
  diagram: boolean,
): ReadonlySet<Command> {
  return new Set<Command>([
    ...(tagOpen ? [] : (['earlier', 'later', 'latest', 'span10m', 'span1h', 'span4h'] as const)),
    ...(diagram ? [] : (['diagram'] as const)),
    ...(incident && topTag(incident) ? [] : (['topTag'] as const)),
    ...(incident ? [] : (['verdict', 'trend', 'copilot', 'fieldMessage', 'securityPack'] as const)),
    ...(incident?.status === 'open' ? [] : (['acknowledge'] as const)),
    ...(incident?.status === 'cleared' ? [] : (['resolve'] as const)),
  ]);
}

/** What each command does now. */
export function commands(options: Options): Record<Command, () => void> {
  const { incident, unavailable, folded, headings, filterInput } = options;
  const { step, onDeselect, onRecord, onPopup, onOverlay } = options;
  const popup = (name: PopupName) => () => {
    if (!unavailable.has(name)) onPopup(name);
  };

  return {
    next: () => step(1),
    previous: () => step(-1),
    nextNew: options.toNextNew,
    open: options.onOpen,
    close: () =>
      document.activeElement === headings.incident.current
        ? headings.incident.current?.blur()
        : options.onClose(),
    acknowledge: () => {
      if (incident?.status === 'open')
        onRecord((operator) => ({ kind: 'ack', incident, body: { operator } }));
    },
    verdict: popup('verdict'),
    resolve: popup('resolve'),
    trend: () => {
      headings.trend.current?.focus();
      // Focus alone stops scrolling once the heading shows, with the charts still out of sight.
      headings.trend.current?.scrollIntoView({ block: 'start' });
    },
    topTag: options.onTopTag,
    diagram: options.onDiagram,
    earlier: () => options.onMove(-1),
    later: () => options.onMove(1),
    latest: () => options.onWindow({ until: null }),
    span10m: () => options.onWindow({ span: '10m' }),
    span1h: () => options.onWindow({ span: '1h' }),
    span4h: () => options.onWindow({ span: '4h' }),
    copilot: () => headings.copilot.current?.focus(),
    fieldMessage: popup('fieldMessage'),
    securityPack: popup('securityPack'),
    filter: () => filterInput.current?.focus(),
    goAlarms: options.onShowAll,
    goOverview: onDeselect,
    goHandover: options.onHandover,
    sidebar: () => setPreferences({ sidebar: folded ? 'open' : 'folded' }),
    palette: () => onOverlay('palette'),
    theme: () =>
      setPreferences({
        theme: getComputedStyle(document.documentElement).colorScheme === 'dark' ? 'light' : 'dark',
      }),
    help: () => onOverlay('help'),
  };
}
