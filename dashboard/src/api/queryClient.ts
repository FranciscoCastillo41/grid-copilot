import { QueryClient } from '@tanstack/react-query';

/**
 * `always`: the alert service may be on this machine or the plant network, so "the browser is offline" says nothing
 * about it. By default an acknowledgement would wait, unsent, while the screen showed it as done.
 */
export const createQueryClient = (): QueryClient =>
  new QueryClient({
    defaultOptions: { queries: { networkMode: 'always' }, mutations: { networkMode: 'always' } },
  });
