import { expect, it } from 'vitest';
import { backoffMs, createSseParser } from '@/lib/sse';

it('reads events split across chunks, skipping keep-alives', () => {
  const parser = createSseParser();
  expect(parser.push(': keep-alive\n\nid: 4\nevent: opened\nda')).toEqual([]);
  expect(parser.push('ta: {"a":1}\n\nid: 5\r\ndata: x\r\ndata: y\r\n\r\n')).toEqual([
    { id: '4', data: '{"a":1}' },
    { id: '5', data: 'x\ny' },
  ]);
});

it('backs off from about a second to at most thirty', () => {
  expect(backoffMs(0, 0)).toBe(500);
  expect(backoffMs(3, 1)).toBe(8000);
  expect(backoffMs(40, 1)).toBe(30_000);
});
