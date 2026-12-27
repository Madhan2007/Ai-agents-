import '@testing-library/jest-dom/vitest';

// jsdom does not implement scrollIntoView or speechSynthesis by default
if (!Element.prototype.scrollIntoView) {
  Element.prototype.scrollIntoView = () => undefined;
}
