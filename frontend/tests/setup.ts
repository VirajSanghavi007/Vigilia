import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterEach, beforeEach } from "vitest";
import { primeSession, resetSession } from "../src/lib/session";
import { TEST_ME } from "./fakeLedgerApi";

// The app shell sits behind the sign-in gate: start every test signed in.
// Tests about signing in call resetSession() themselves.
beforeEach(() => primeSession(TEST_ME));
afterEach(() => {
  cleanup();
  resetSession();
});

// Recharts' ResponsiveContainer needs ResizeObserver, which jsdom lacks.
class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
globalThis.ResizeObserver ??= ResizeObserverStub as unknown as typeof ResizeObserver;
