import '@testing-library/jest-dom/vitest';
import { cleanup, configure } from '@testing-library/react';
import { afterEach, vi } from 'vitest';

// How long findBy* and waitFor may wait. A pane loads its chart and its code on demand, which takes longer than the
// default second when every core is busy.
configure({ asyncUtilTimeout: 5_000 });

// jsdom has no layout: give the virtualised feed a height, so it renders rows.
Object.defineProperty(HTMLElement.prototype, 'clientHeight', { configurable: true, value: 800 });
Object.defineProperty(HTMLElement.prototype, 'clientWidth', { configurable: true, value: 360 });
// Nor media queries: tests run at a width where the sidebar is unfolded.
window.matchMedia = (media) =>
  Object.assign(new EventTarget(), { matches: true, media }) as unknown as MediaQueryList;
Element.prototype.scrollTo = () => {};
window.scrollTo = () => {};
Element.prototype.scrollIntoView = () => {};

// Nor a canvas or anything that watches sizes. The drawing itself is checked in Playwright (tests/ui).
window.ResizeObserver = class {
  observe() {}
  unobserve() {}
  disconnect() {}
};
vi.mock('uplot', () => ({
  default: class {
    setData() {}
    setSize() {}
    redraw() {}
    destroy() {}
  },
}));
Object.defineProperty(document, 'fonts', { configurable: true, value: { ready: Promise.resolve() } });

afterEach(() => {
  cleanup();
  localStorage.clear();
  sessionStorage.clear();
});
