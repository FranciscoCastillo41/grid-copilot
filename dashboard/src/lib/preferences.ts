type Theme = 'system' | 'light' | 'dark';
/** `auto` folds the sidebar when the window is too narrow for it; the other two are the operator's choice. */
type Sidebar = 'auto' | 'open' | 'folded';
export type Preferences = { theme: Theme; operator: string; sidebar: Sidebar };

const KEY = 'grid-console';
const DEFAULTS: Preferences = { theme: 'system', operator: '', sidebar: 'auto' };
const isTheme = (value: unknown): value is Theme =>
  value === 'system' || value === 'light' || value === 'dark';
const isSidebar = (value: unknown): value is Sidebar =>
  value === 'auto' || value === 'open' || value === 'folded';

function load(): Preferences {
  try {
    const raw: unknown = JSON.parse(localStorage.getItem(KEY) ?? '{}');
    if (typeof raw !== 'object' || raw === null) return DEFAULTS;
    const theme = 'theme' in raw && isTheme(raw.theme) ? raw.theme : DEFAULTS.theme;
    const operator = 'operator' in raw && typeof raw.operator === 'string' ? raw.operator : DEFAULTS.operator;
    const sidebar = 'sidebar' in raw && isSidebar(raw.sidebar) ? raw.sidebar : DEFAULTS.sidebar;
    return { theme, operator, sidebar };
  } catch {
    return DEFAULTS; // storage blocked or corrupt: the console must still open
  }
}

let current = load();
const listeners = new Set<() => void>();

export const getPreferences = (): Preferences => current;

export function subscribePreferences(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function setPreferences(change: Partial<Preferences>): void {
  current = { ...current, ...change };
  try {
    localStorage.setItem(KEY, JSON.stringify(current));
  } catch {
    // Storage blocked: the choice still holds until the page closes.
  }
  for (const listener of listeners) listener();
}
