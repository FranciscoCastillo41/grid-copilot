import { setupWorker } from 'msw/browser';
import { createHandlers, scenarios } from './handlers';

// Pick a scenario in the browser console: sessionStorage.scenario = 'flood', then reload.
const scenario = scenarios.find((name) => name === sessionStorage.getItem('scenario')) ?? 'shift';

await setupWorker(...createHandlers(scenario)).start({ quiet: true, onUnhandledFrame: 'bypass' });
performance.mark('mocks-ready');
await import('../src/app/main');
