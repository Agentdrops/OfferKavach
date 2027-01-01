import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterEach } from "vitest";

afterEach(() => {
  cleanup();
  // Route tests run without a browser window.
  if (typeof window !== "undefined") window.sessionStorage.clear();
});
