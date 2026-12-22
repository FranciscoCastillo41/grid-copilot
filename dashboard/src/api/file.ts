import type { z } from 'zod';

/** Reads a JSON file that is served beside the page, checked like any other answer. */
export async function readFile<T>(url: string, schema: z.ZodType<T>): Promise<T> {
  const response = await fetch(url);
  if (!response.ok) throw new Error(`The server answered ${response.status}`);
  return schema.parse(await response.json());
}
