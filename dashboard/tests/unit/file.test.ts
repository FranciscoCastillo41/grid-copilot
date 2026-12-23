import { HttpResponse, http } from 'msw/http';
import { setupServer } from 'msw/node';
import { afterAll, afterEach, beforeAll, expect, it, vi } from 'vitest';
import { z } from 'zod';
import { readFile } from '@/api/file';

const FILE = 'http://localhost:3000/recording.json';
const schema = z.object({ plant: z.object({ id: z.string() }) });
const server = setupServer();

beforeAll(() => server.listen());
afterEach(() => vi.restoreAllMocks());
afterAll(() => server.close());

it('gives back what the file holds', async () => {
  server.use(http.get(FILE, () => HttpResponse.json({ plant: { id: 'hai-01' } })));
  expect(await readFile(FILE, schema)).toEqual({ plant: { id: 'hai-01' } });
});

it.each([
  {
    what: 'the wrong shape',
    answer: () => HttpResponse.json({ plant: { id: 7 } }),
    says: 'The file is not one this page can read (plant.id)',
  },
  {
    what: 'not JSON',
    answer: () => HttpResponse.text('<html>'),
    says: 'The file is not one this page can read',
  },
  {
    what: 'a refusal',
    answer: () => new HttpResponse(null, { status: 404 }),
    says: 'The server answered 404',
  },
  { what: 'no connection', answer: () => HttpResponse.error(), says: 'The file could not be downloaded' },
])('says in plain words what is wrong: $what', async ({ answer, says }) => {
  server.use(http.get(FILE, answer));
  await expect(readFile(FILE, schema)).rejects.toThrow(new Error(says));
});

it('gives up on a download that stalls half way', async () => {
  const timeout = new AbortController();
  const limit = vi.spyOn(AbortSignal, 'timeout').mockReturnValue(timeout.signal);
  server.use(
    http.get(FILE, () => {
      const stalled = new ReadableStream<Uint8Array>({
        start: (body) => body.enqueue(new TextEncoder().encode('{"plant":')),
      });
      return new HttpResponse(stalled);
    }),
  );
  const reading = readFile(FILE, schema);
  timeout.abort();
  await expect(reading).rejects.toThrow('The file did not arrive within 60 s');
  expect(limit).toHaveBeenCalledWith(60_000);
});
