export type ServerEvent = { id: string | null; data: string };

/**
 * Splits a text/event-stream into events. `push` takes any chunk of text and returns the events it completed;
 * comments (the service's keep-alives) complete nothing. CRLF and split chunks are handled.
 */
export function createSseParser(): { push: (chunk: string) => ServerEvent[] } {
  let buffer = '';
  let id: string | null = null;
  let data: string[] = [];

  function line(text: string): ServerEvent | null {
    if (text === '') {
      const event = data.length > 0 ? { id, data: data.join('\n') } : null;
      data = [];
      return event;
    }
    const colon = text.indexOf(':');
    const field = colon === -1 ? text : text.slice(0, colon);
    const value = colon === -1 ? '' : text.slice(colon + 1).replace(/^ /, '');
    if (field === 'id') id = value;
    if (field === 'data') data.push(value);
    return null;
  }

  return {
    push(chunk) {
      const lines = (buffer + chunk).split(/\r?\n/);
      buffer = lines.pop() ?? '';
      return lines.map(line).filter((event) => event !== null);
    },
  };
}

/** Reconnect delay: doubles from 1 s to a cap of 30 s, with up to half of it random so clients spread out. */
export function backoffMs(attempt: number, random: number): number {
  const full = Math.min(30_000, 1000 * 2 ** attempt);
  return Math.round(full / 2 + (full / 2) * random);
}
