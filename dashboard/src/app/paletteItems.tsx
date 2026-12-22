import type { PaletteItem } from '@/features/palette/CommandPalette';
import type { components } from '@/gen/alerts-api';
import type { SectionKey } from '@/lib/feed';
import { alarmKey, PROCESSES, type ProcessKey, processName, topTag } from '@/lib/incidents';
import { type Command, shortcuts } from '@/lib/shortcuts';
import { AlarmGlyph } from '@/ui/AlarmGlyph';

type Schemas = components['schemas'];
type Options = {
  handlers: Record<Command, () => void>;
  /** Commands that have nothing to act on now. */
  unavailable: ReadonlySet<Command>;
  incidents: readonly Schemas['Incident'][];
  plants: readonly Schemas['Plant'][];
  tags: ReadonlyMap<string, ReadonlyMap<string, Schemas['Tag']>>;
  onSelect: (id: string) => void;
  onView: (view: SectionKey) => void;
  onPlant: (plant: string) => void;
  onTag: (plant: string, tag: string) => void;
  onDiagram: (plant: string, process: ProcessKey) => void;
  onSetName: () => void;
};

const VIEWS = {
  open: 'New alarms',
  acknowledged: 'Acknowledged alarms',
  cleared: 'Cleared alarms',
  resolved: 'Resolved alarms',
} as const;

/** Everything the command palette can do: every shortcut, view, active alarm, tag and plant (DESIGN.md 8.6). */
export function paletteItems(options: Options): PaletteItem[] {
  const { handlers, unavailable, incidents, plants, tags, onSelect, onView, onPlant, onTag } = options;
  const { onDiagram, onSetName } = options;
  const commands = (Object.keys(shortcuts) as Command[]).filter(
    (command) => command !== 'palette' && !unavailable.has(command),
  );
  return [
    ...commands.map((command): PaletteItem => {
      const { group, label, keys } = shortcuts[command];
      return {
        id: command,
        group: group === 'Go to' ? group : 'Actions',
        label,
        keys,
        run: handlers[command],
      };
    }),
    { id: 'set-name', group: 'Actions', label: 'Set your name', run: onSetName },
    ...(Object.keys(VIEWS) as SectionKey[]).map(
      (view): PaletteItem => ({
        id: `view ${view}`,
        group: 'Go to',
        label: VIEWS[view],
        run: () => onView(view),
      }),
    ),
    ...incidents.map((incident): PaletteItem => {
      const tag = topTag(incident);
      const state = incident.status === 'open' ? 'new' : incident.status;
      return {
        id: incident.id,
        group: 'Alarms',
        mark: <AlarmGlyph alarm={alarmKey(incident.severity)} cleared={incident.end_reason !== undefined} />,
        label: `${tag ?? 'No tag'} ${tags.get(incident.plant)?.get(tag ?? '')?.description ?? ''}`,
        detail: `${incident.plant} · ${processName(tag)} · ${state}`,
        run: () => onSelect(incident.id),
      };
    }),
    ...[...tags].flatMap(([plant, known]) =>
      [...known.values()].map(
        ({ tag, description }): PaletteItem => ({
          id: `tag ${plant}/${tag}`,
          group: 'Tags',
          label: `${tag} ${description ?? ''}`,
          detail: `${plant} · ${processName(tag)}`,
          typedOnly: true,
          run: () => onTag(plant, tag),
        }),
      ),
    ),
    ...plants.map(
      ({ id }): PaletteItem => ({
        id: `plant ${id}`,
        group: 'Plants',
        label: id,
        detail: 'Show its alarms',
        run: () => onPlant(id),
      }),
    ),
    ...plants.flatMap(({ id }) =>
      (Object.keys(PROCESSES) as ProcessKey[]).map(
        (process): PaletteItem => ({
          id: `diagram ${id}/${process}`,
          group: 'Plants',
          label: `${id} ${PROCESSES[process]}`,
          detail: 'Open its diagram',
          typedOnly: true,
          run: () => onDiagram(id, process),
        }),
      ),
    ),
  ];
}
