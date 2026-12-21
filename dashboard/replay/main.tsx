import '@/gen/tokens.css';
import './page.css';
import { getResponse } from 'msw/utils/get-response';
import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { createPlayer } from './player';
import { ReplayBar } from './ReplayBar';
import { readRecording } from './recording';

const player = createPlayer(readRecording());

// The console runs unchanged. Its requests are answered here, in the page, so there is no server and nothing to
// install, not even a service worker.
const network = window.fetch.bind(window);
window.fetch = async (input, init) => {
  const request = new Request(input, init);
  return (await getResponse(player.handlers, request)) ?? network(request);
};

const bar = document.createElement('div');
bar.className = 'replay-bar';
document.body.prepend(bar);
createRoot(bar).render(
  <StrictMode>
    <ReplayBar player={player} />
  </StrictMode>,
);
await import('@/app/main');
