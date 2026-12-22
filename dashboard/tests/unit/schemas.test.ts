import { expect, it } from 'vitest';
import {
  alertSchema,
  incidentPageSchema,
  plantHistorySchema,
  plantListSchema,
  storedEventSchema,
  tagListSchema,
} from '@/api/schemas';
import openapi from '../../../contracts/alerts_api/openapi.json';

const goldens = import.meta.glob('../../../contracts/fixtures/alert/*.json', {
  eager: true,
  import: 'default',
});

it.each(Object.entries(goldens))('reads the golden event %s without losing a field', (_path, golden) => {
  expect(alertSchema.parse(golden)).toEqual(golden);
});

it('covers every golden event in the contract', () => {
  expect(Object.keys(goldens).length).toBeGreaterThanOrEqual(7);
});

it('reads the examples in the API contract', () => {
  const { paths } = openapi;
  const json = 'application/json';
  incidentPageSchema.parse(paths['/incidents'].get.responses[200].content[json].examples.full.value);
  storedEventSchema.parse(paths['/incidents/{id}/ack'].post.responses[201].content[json].example);
  plantListSchema.parse(paths['/plants'].get.responses[200].content[json].example);
  tagListSchema.parse(paths['/plants/{id}/tags'].get.responses[200].content[json].example);
  plantHistorySchema.parse(paths['/plants/{id}/history'].get.responses[200].content[json].example);
});

it('refuses an incident with a status it does not know', () => {
  const [first] =
    openapi.paths['/incidents'].get.responses[200].content['application/json'].examples.full.value.incidents;
  expect(
    incidentPageSchema.safeParse({ incidents: [{ ...first, status: 'new' }], next_cursor: null }).success,
  ).toBe(false);
});
