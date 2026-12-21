/** The start of the id of the request that failed, to quote when asking for help; null when it never had one. */
export const requestIdOf = (error: unknown): string | null =>
  error instanceof Error && 'requestId' in error && typeof error.requestId === 'string'
    ? error.requestId.slice(0, 12)
    : null;
