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
  | 'topTag'
  | 'copilot'
  | 'fieldMessage'
  | 'securityPack'
  | 'earlier'
  | 'later'
  | 'latest'
  | 'span10m'
  | 'span1h'
  | 'span4h'
  | 'diagram'
  | 'goAlarms'
  | 'goOverview'
  | 'goHandover'
  | 'sidebar'
  | 'filter'
  | 'theme'
  | 'help';

export type Shortcut = { keys: string; label: string; group: 'Alarms' | 'Tag' | 'Go to' | 'Console' };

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
  topTag: { keys: 't', label: 'Open the top tag', group: 'Alarms' },
  copilot: { keys: 'e', label: 'Go to the copilot explanation', group: 'Alarms' },
  fieldMessage: { keys: 'c', label: 'Write a message for the field', group: 'Alarms' },
  securityPack: { keys: 's', label: 'Write a pack for OT security', group: 'Alarms' },
  filter: { keys: '/', label: 'Filter the feed', group: 'Alarms' },
  close: { keys: 'escape', label: 'Close what is in front, then the alarm', group: 'Alarms' },
  earlier: { keys: ',', label: 'Look earlier', group: 'Tag' },
  later: { keys: '.', label: 'Look later', group: 'Tag' },
  latest: { keys: '0', label: 'Follow the newest reading', group: 'Tag' },
  span10m: { keys: '1', label: 'Show 10 minutes', group: 'Tag' },
  span1h: { keys: '2', label: 'Show 1 hour', group: 'Tag' },
  span4h: { keys: '3', label: 'Show 4 hours', group: 'Tag' },
  diagram: { keys: 'd', label: 'Plant diagram', group: 'Go to' },
  goAlarms: { keys: 'g a', label: 'All active alarms', group: 'Go to' },
  goOverview: { keys: 'g o', label: 'Overview of every plant', group: 'Go to' },
  goHandover: { keys: 'g h', label: 'Shift handover', group: 'Go to' },
  palette: { keys: 'mod+k', label: 'Command palette', group: 'Console' },
  sidebar: { keys: '[', label: 'Fold or unfold the sidebar', group: 'Console' },
  theme: { keys: 'g t', label: 'Switch light or dark', group: 'Console' },
  help: { keys: '?', label: 'Keyboard help', group: 'Console' },
};
