import type { z } from 'zod';
import { problemSchema } from './schemas';

const TIMEOUT_MS = 10_000;

/** Why a request failed, in words an operator can read, with the id that finds it in the service's logs. */
class ApiError extends Error {
  override name = 'ApiError';
  readonly code: string;
  readonly requestId: string;

  constructor(message: string, code: string, requestId: string) {
    super(message);
    this.code = code;
    this.requestId = requestId;
  }
}

const hex = (bytes: number) =>
  Array.from(crypto.getRandomValues(new Uint8Array(bytes)), (b) => b.toString(16).padStart(2, '0')).join('');

type Options = { body?: unknown; signal?: AbortSignal | undefined };

/** A W3C trace id for one request, sent as `traceparent` and shown to the operator if it fails. */
export const newRequestId = (): string => hex(16);

/** Sends one request; a refusal becomes an ApiError with the service's own reason. */
export async function send(
  path: string,
  requestId: string,
  headers: Record<string, string>,
  options: Options,
): Promise<Response> {
  const { body, signal } = options;
  try {
    const response = await fetch(`/api${path}`, {
      method: body === undefined ? 'GET' : 'POST',
      headers: { ...headers, traceparent: `00-${requestId}-${hex(8)}-01` },
      ...(body === undefined ? {} : { body: JSON.stringify(body) }),
      ...(signal ? { signal } : {}),
    });
    if (response.ok) return response;
    const problem = problemSchema.safeParse(await response.json().catch(() => null));
    if (problem.success && problem.data.code === 'forbidden') {
      throw new ApiError('This console is not allowed to do that', problem.data.code, requestId);
    }
    if (problem.success) throw new ApiError(problem.data.detail, problem.data.code, requestId);
    throw new ApiError(`The alert service answered ${response.status}`, 'http_error', requestId);
  } catch (error) {
    if (error instanceof ApiError || signal?.aborted) throw error;
    throw new ApiError('The alert service cannot be reached', 'unreachable', requestId);
  }
}

/** A JSON request, checked against the contract: an answer that does not match is an error, never `undefined`. */
export async function request<T>(path: string, schema: z.ZodType<T>, options: Options = {}): Promise<T> {
  const timeout = AbortSignal.timeout(TIMEOUT_MS);
  const signal = options.signal ? AbortSignal.any([options.signal, timeout]) : timeout;
  const headers = options.body === undefined ? {} : { 'Content-Type': 'application/json' };
  const requestId = newRequestId();
  const response = await send(path, requestId, headers, { ...options, signal }).catch((error: unknown) => {
    if (timeout.aborted) {
      throw new ApiError('The alert service did not answer within 10 s', 'timeout', requestId);
    }
    throw error;
  });
  const parsed = schema.safeParse(await response.json().catch(() => null));
  if (parsed.success) return parsed.data;
  const where = parsed.error.issues[0]?.path.join('.') ?? '';
  throw new ApiError(
    `The alert service sent an answer this console cannot read (${where})`,
    'schema',
    requestId,
  );
}
