import '@/gen/tokens.css';
import '@/app/global.css';
import './page.css';
import { getResponse } from 'msw/utils/get-response';
import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { readFile } from '@/api/file';
import { Failure } from '@/ui/Failure';
import { createPlayer } from './player';
import { ReplayBar } from './ReplayBar';
import { recordingSchema } from './recording';
// Fetched beside the code, not inside it: it is larger than all of the console.
import recordingUrl from './recording.json?url';

async function start(): Promise<void> {
  const player = createPlayer(await readFile(recordingUrl, recordingSchema));

  // The console runs unchanged. Its requests are answered here, in the page, so there is no server and nothing to
  // install, not even a service worker.
  const network = window.fetch.bind(window);
  window.fetch = async (input, init) => {
    const request = new Request(input, init);
    return (await getResponse(player.handlers, request)) ?? network(request);
  };

  // Before the bar: without the console there is nothing to replay.
  await import('@/app/main').catch((cause: unknown) => {
    throw new Error('The console could not be downloaded', { cause });
  });

  const bar = document.createElement('div');
  bar.className = 'replay-bar';
  document.body.prepend(bar);
  createRoot(bar).render(
    <StrictMode>
      <ReplayBar player={player} />
    </StrictMode>,
  );
}

start().catch((error: unknown) => {
  const root = document.getElementById('root');
  if (!root) throw error;
  createRoot(root).render(
    <Failure title="The replay could not be loaded" error={error} onRetry={() => window.location.reload()} />,
  );
});
