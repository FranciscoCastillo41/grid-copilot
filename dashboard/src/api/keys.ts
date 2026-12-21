/** Every query key, so a cache write and the query it updates can never disagree. */
export const keys = {
  active: ['incidents', 'active'] as const,
  incidentHistories: ['incidents', 'one'] as const,
  incident: (id: string) => ['incidents', 'one', id] as const,
  plants: ['plants'] as const,
  tags: (plant: string) => ['plants', plant, 'tags'] as const,
  stream: ['stream'] as const,
  acknowledge: ['acknowledge'] as const,
};
