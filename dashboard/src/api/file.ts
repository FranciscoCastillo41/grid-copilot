import type { z } from 'zod';

/** Long enough for a slow connection. Without a limit, a download that stalls would never offer to try again. */
const TIMEOUT_MS = 60_000;

/** Reads a JSON file that is served beside the page, checked like any other answer. */
export async function readFile<T>(url: string, schema: z.ZodType<T>): Promise<T> {
  const parsed = schema.safeParse(asJson(await download(url)));
  if (parsed.success) return parsed.data;
  const where = parsed.error.issues[0]?.path.join('.');
  throw new Error(`The file is not one this page can read${where ? ` (${where})` : ''}`);
}

async function download(url: string): Promise<string> {
  const signal = AbortSignal.timeout(TIMEOUT_MS);
  const failed = (cause: unknown) => {
    const why = signal.aborted ? 'did not arrive within 60 s' : 'could not be downloaded';
    return new Error(`The file ${why}`, { cause });
  };
  const response = await fetch(url, { signal }).catch((error: unknown) => {
    throw failed(error);
  });
  if (!response.ok) throw new Error(`The server answered ${response.status}`);
  return response.text().catch((error: unknown) => {
    throw failed(error);
  });
}

function asJson(text: string): unknown {
  try {
    return JSON.parse(text);
  } catch {
    return null;
  }
}
