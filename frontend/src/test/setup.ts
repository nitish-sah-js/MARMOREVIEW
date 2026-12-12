import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterEach } from "vitest";

// Without the globals option, testing-library does not clean up by itself.
afterEach(cleanup);
