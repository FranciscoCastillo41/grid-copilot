import { createRootRoute, createRoute, createRouter, type RouterHistory } from '@tanstack/react-router';
import { isSectionKey } from '@/lib/feed';
import { isShiftKey } from '@/lib/handover';
import { isSpanKey } from '@/lib/tagWindow';
import { Console } from './Console';
import type { Search } from './usePlace';

const rootRoute = createRootRoute();

const consoleRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: '/',
  // The selection, the filter and the tag's window live in the URL: a link or a reload lands on the same screen. The parser turns
  // digits into numbers, so an all-digit filter comes back as text here.
  validateSearch: ({
    incident,
    q,
    view,
    plant,
    tag,
    span,
    until,
    diagram,
    handover,
  }: Record<string, unknown>): Search => ({
    ...(typeof incident === 'string' ? { incident } : {}),
    ...(typeof q === 'string' || typeof q === 'number' ? { q: String(q) } : {}),
    ...(isSectionKey(view) ? { view } : {}),
    ...(typeof plant === 'string' ? { plant } : {}),
    ...(typeof tag === 'string' ? { tag } : {}),
    ...(isSpanKey(span) ? { span } : {}),
    ...(typeof until === 'number' && Number.isSafeInteger(until) && until > 0 ? { until } : {}),
    ...(typeof diagram === 'string' ? { diagram } : {}),
    ...(isShiftKey(handover) ? { handover } : {}),
  }),
  component: Console,
});

export const createConsoleRouter = (history: RouterHistory) =>
  createRouter({
    routeTree: rootRoute.addChildren([consoleRoute]),
    history,
    basepath: import.meta.env.BASE_URL,
  });

export type ConsoleRouter = ReturnType<typeof createConsoleRouter>;

declare module '@tanstack/react-router' {
  interface Register {
    router: ConsoleRouter;
  }
}
