import { type QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { RouterProvider } from '@tanstack/react-router';
import { useEffect } from 'react';
import { followStream } from '@/api/stream';
import { usePreferences } from '@/ui/usePreferences';
import type { ConsoleRouter } from './router';

type Props = { client: QueryClient; router: ConsoleRouter };

export function App({ client, router }: Props) {
  const { theme } = usePreferences();

  useEffect(() => {
    if (theme === 'system') delete document.documentElement.dataset.theme;
    else document.documentElement.dataset.theme = theme;
  }, [theme]);

  useEffect(() => {
    // Paper is white, and browsers leave dark backgrounds out: light text would vanish.
    const root = document.documentElement;
    const before = () => {
      root.dataset.theme = 'light';
    };
    const after = () => {
      if (theme === 'system') delete root.dataset.theme;
      else root.dataset.theme = theme;
    };
    window.addEventListener('beforeprint', before);
    window.addEventListener('afterprint', after);
    return () => {
      window.removeEventListener('beforeprint', before);
      window.removeEventListener('afterprint', after);
    };
  }, [theme]);

  useEffect(() => {
    const connection = new AbortController();
    void followStream(client, connection.signal);
    return () => connection.abort();
  }, [client]);

  return (
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>
  );
}
