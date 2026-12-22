export type Command =
  | 'palette'
  | 'next'
  | 'previous'
  | 'nextNew'
  | 'open'
  | 'close'
  | 'acknowledge'
  | 'verdict'
  | 'resolve'
  | 'trend'
  | 'copilot'
  | 'fieldMessage'
  | 'securityPack'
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
  verdict: { keys: 'v', label: 'Give a verdict', group: 'Alarms' },
  resolve: { keys: 'r', label: 'Resolve a cleared alarm', group: 'Alarms' },
  trend: { keys: 'l', label: 'Go to the trend', group: 'Alarms' },
  copilot: { keys: 'e', label: 'Go to the copilot explanation', group: 'Alarms' },
  fieldMessage: { keys: 'c', label: 'Write a message for the field', group: 'Alarms' },
  securityPack: { keys: 's', label: 'Write a pack for OT security', group: 'Alarms' },
  filter: { keys: '/', label: 'Filter the feed', group: 'Alarms' },
  close: { keys: 'escape', label: 'Close the detail', group: 'Alarms' },
  goAlarms: { keys: 'g a', label: 'All active alarms', group: 'Go to' },
  goOverview: { keys: 'g o', label: 'Overview of every plant', group: 'Go to' },
  palette: { keys: 'mod+k', label: 'Command palette', group: 'Console' },
  sidebar: { keys: '[', label: 'Fold or unfold the sidebar', group: 'Console' },
  theme: { keys: 'g t', label: 'Switch light or dark', group: 'Console' },
  help: { keys: '?', label: 'Keyboard help', group: 'Console' },
};
