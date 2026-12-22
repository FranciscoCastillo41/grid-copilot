/** Every query key, so a cache write and the query it updates can never disagree. */
export const keys = {
  active: ['incidents', 'active'] as const,
  incidentHistories: ['incidents', 'one'] as const,
  incident: (id: string) => ['incidents', 'one', id] as const,
  /** Incidents that are over: earlier ones like this one, and the resolved list. */
  pastIncidents: ['incidents', 'past'] as const,
  similar: (id: string) => ['incidents', 'past', 'similar', id] as const,
  resolved: (plant: string | null) => ['incidents', 'past', 'resolved', plant] as const,
  plants: ['plants'] as const,
  tags: (plant: string) => ['plants', plant, 'tags'] as const,
  history: (plant: string, incident: string) => ['plants', plant, 'history', incident] as const,
  tagHistory: (plant: string, tag: string, span: string, until: number | null) =>
    ['plants', plant, 'history', 'tag', tag, span, until] as const,
  readings: (plant: string, tag: string, until: number | null) =>
    ['plants', plant, 'history', 'readings', tag, until] as const,
  current: (plant: string, tags: readonly string[]) => ['plants', plant, 'history', 'current', tags] as const,
  stream: ['stream'] as const,
  action: ['action'] as const,
};
