import { useQuery } from '@tanstack/react-query';
import { Activity, useRef, useState } from 'react';
import { usePendingActions, withPending } from '@/api/actions';
import { incidentQuery } from '@/api/incidents';
import { AlertFeed } from '@/features/alerts-feed/AlertFeed';
import { useFeed } from '@/features/alerts-feed/useFeed';
import { CommandPalette } from '@/features/palette/CommandPalette';
import { KeyboardHelp } from '@/features/palette/KeyboardHelp';
import { PlantsPanel } from '@/features/plants/PlantsPanel';
import type { TrendMover } from '@/features/tag/TagTrend';
import type { FeedRow } from '@/lib/feed';
import { topTag } from '@/lib/incidents';
import { PaneBoundary } from '@/ui/PaneBoundary';
import { usePreferences } from '@/ui/usePreferences';
import { useWideViewport } from '@/ui/useWideViewport';
import { Announcer } from './Announcer';
import styles from './Console.module.css';
import { commands, unavailableCommands } from './commands';
import { Detail } from './Detail';
import { useKeymap } from './keymap';
import { Nav } from './Nav';
import { OperatorField } from './OperatorField';
import { paletteItems } from './paletteItems';
import { TagDetail } from './TagDetail';
import { useOverlay } from './useOverlay';
import { usePlace } from './usePlace';
import { usePopup } from './usePopup';
import { useRecord } from './useRecord';
import { useSelection } from './useSelection';

/** The operator's screen: alarms on the left, always; the selected one in the middle. */
export function Console() {
  const place = usePlace();
  const { selected, filter, view, plant, tag, select, narrow, setFilter, openTag, closeTag } = place;
  const [expanded, setExpanded] = useState<ReadonlySet<string>>(new Set());
  const { overlay, show, overlayProps } = useOverlay();
  const filterInput = useRef<HTMLInputElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const { operator, sidebar } = usePreferences();
  const wide = useWideViewport();
  const folded = sidebar === 'folded' || (sidebar === 'auto' && !wide);
  const { record, askingName, onNameOpenChange, onNameSaved } = useRecord(operator);
  const copilot = useRef<HTMLHeadingElement>(null);
  const trend = useRef<HTMLHeadingElement>(null);
  const mover = useRef<TrendMover>(null);
  const headings = { incident: heading, trend, copilot };
  const feed = useFeed({ view, plant, filter, selected, expanded });
  const { rows, incidents, plants, stalePlants, tags } = feed;
  const pending = usePendingActions();
  // Resolved incidents, and any the list has not brought yet, are known from their own address only.
  const own = useQuery({ ...incidentQuery(selected ?? ''), enabled: selected !== null });
  const incident = incidents?.find((i) => i.id === selected) ?? (own.data && withPending(own.data, pending));

  const toggleGroup = ({
    key,
    expanded: isOpen,
    incidents: members,
  }: Extract<FeedRow, { type: 'group' }>) => {
    setExpanded((keys) => (isOpen ? new Set([...keys].filter((k) => k !== key)) : new Set([...keys, key])));
    // The selection keeps its group open, so closing the group hands it to the first alarm, which stands for it.
    const first = members[0];
    if (isOpen && first && members.some((i) => i.id === selected)) select(first.id);
  };
  const { followFocus, step, toNextNew, selectedGroup } = useSelection({
    rows,
    selected,
    behind: tag !== null,
    select,
  });
  // Behind a tag the alarm is out of sight: nothing may be recorded about it from there.
  const inSight = tag === null ? incident : undefined;
  const unavailable = unavailableCommands(inSight, tag !== null);
  const { popup, setPopup } = usePopup(inSight, unavailable);
  const handlers = commands({
    incident: inSight,
    unavailable,
    folded,
    headings,
    filterInput,
    step,
    toNextNew,
    onOpen: () => {
      const group = selectedGroup();
      if (tag) closeTag();
      else if (group) toggleGroup(group);
      else heading.current?.focus();
    },
    onTopTag: () => {
      const top = inSight && topTag(inSight);
      if (top) openTag(inSight.plant, top);
    },
    onMove: (direction) => mover.current?.move(direction),
    onWindow: (to) => tag && place.setWindow({ ...place.window, ...to }),
    onClose: () => (tag ? closeTag() : select(null)),
    onDeselect: () => select(null),
    onShowAll: () => narrow({}),
    onRecord: record,
    onPopup: setPopup,
    onOverlay: show,
  });
  useKeymap(handlers);

  const items = () =>
    paletteItems({
      handlers,
      unavailable,
      incidents: incidents ?? [],
      plants: plants.data ?? [],
      tags,
      onSelect: select,
      onView: (next) => narrow({ view: next }),
      onPlant: (id) => narrow({ plant: id }),
      onTag: openTag,
      onSetName: () => onNameOpenChange(true),
    });
  const newCount = incidents?.filter((i) => i.status === 'open').length;

  return (
    <div className={`${styles.console} ${folded ? '' : styles.unfolded}`}>
      <title>
        {newCount === undefined ? 'Alarms: not loaded' : newCount > 0 ? `(${newCount}) Alarms` : 'Alarms'}
      </title>
      <Nav
        plants={plants}
        stalePlants={stalePlants}
        moreCleared={feed.moreCleared}
        incidents={incidents}
        view={view}
        plant={plant}
        folded={folded}
        handlers={handlers}
        onView={(next) => narrow(next === null ? {} : { view: next })}
        onPlant={(id) => narrow({ plant: id })}
      >
        <OperatorField
          operator={operator}
          folded={folded}
          open={askingName}
          onOpenChange={onNameOpenChange}
          onSaved={onNameSaved}
        />
      </Nav>
      <main className={styles.panes}>
        <h1 className="visually-hidden">Operator console</h1>
        <PaneBoundary name="Alarms">
          <AlertFeed
            feed={feed}
            view={view}
            plant={plant}
            filter={filter}
            filterInput={filterInput}
            selected={selected}
            onFilter={setFilter}
            onShowAll={handlers.goAlarms}
            followFocus={followFocus}
            onSelect={(id) => (id === selected && !tag ? heading.current?.focus() : select(id))}
            onToggleGroup={toggleGroup}
          />
        </PaneBoundary>
        {selected === null && tag === null ? (
          <div className={styles.overview}>
            <PaneBoundary name="Plants">
              <PlantsPanel plants={plants} incidents={incidents} />
            </PaneBoundary>
          </div>
        ) : null}
        {/* Behind a tag the alarm keeps its place: closing the tag shows it as it was left. */}
        {selected === null ? null : (
          <Activity mode={tag ? 'hidden' : 'visible'}>
            <Detail
              incident={incident}
              query={own}
              feed={feed}
              operator={operator}
              popup={popup}
              headings={headings}
              onPopup={setPopup}
              onRecord={record}
              onSelect={select}
              onOpenTag={openTag}
            />
          </Activity>
        )}
        {tag ? (
          <TagDetail
            key={`${tag.plant}/${tag.name}`}
            tag={tag}
            window={place.window}
            feed={feed}
            mover={mover}
            overAlarm={selected !== null}
            onWindow={place.setWindow}
            onSelect={select}
            onClose={closeTag}
          />
        ) : null}
      </main>
      <Announcer incidents={incidents} />
      {overlay === 'palette' ? <CommandPalette items={items()} {...overlayProps} /> : null}
      {overlay === 'help' ? <KeyboardHelp {...overlayProps} /> : null}
    </div>
  );
}
