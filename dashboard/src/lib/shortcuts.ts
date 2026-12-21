export type Command =
  | 'palette'
  | 'next'
  | 'previous'
  | 'nextNew'
  | 'open'
  | 'close'
  | 'acknowledge'
  | 'goAlarms'
  | 'goOverview'
  | 'sidebar'
  | 'filter'
  | 'theme'
  | 'help';

export type Shortcut = { keys: string; label: string; group: 'Alarms' | 'Go to' | 'Console' };

/** Every global shortcut (DESIGN.md 8.7). `keys` is a space-separated sequence; `mod` is ⌘ or Ctrl. */
export const shortcuts: Record<Command, Shortcut> = {
  next: { keys: 'j', label: 'Next alarm', group: 'Alarms' },
  previous: { keys: 'k', label: 'Previous alarm', group: 'Alarms' },
  nextNew: { keys: 'n', label: 'Next new alarm', group: 'Alarms' },
  open: { keys: 'enter', label: 'Open the selected alarm or group', group: 'Alarms' },
  acknowledge: { keys: 'a', label: 'Acknowledge', group: 'Alarms' },
  filter: { keys: '/', label: 'Filter the feed', group: 'Alarms' },
  close: { keys: 'escape', label: 'Close the detail', group: 'Alarms' },
  goAlarms: { keys: 'g a', label: 'All active alarms', group: 'Go to' },
  goOverview: { keys: 'g o', label: 'Overview of every plant', group: 'Go to' },
  palette: { keys: 'mod+k', label: 'Command palette', group: 'Console' },
  sidebar: { keys: '[', label: 'Fold or unfold the sidebar', group: 'Console' },
  theme: { keys: 'g t', label: 'Switch light or dark', group: 'Console' },
  help: { keys: '?', label: 'Keyboard help', group: 'Console' },
};
