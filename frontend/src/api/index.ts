/**
 * Every call to the API, and the shapes it answers with.
 *
 * The calls are grouped by subject (accounts, catalogue, admin, rooms) and joined into
 * the one `api` object the pages' hooks use. `__tests__/apiContract.test.ts` checks every
 * one of them against the server's own list of routes.
 */
import { accounts } from "./accounts";
import { admin } from "./admin";
import { catalogue } from "./catalogue";
import { phoneUpload } from "./phoneUpload";
import { rooms } from "./rooms";

export * from "./types";
export { ApiError, detailMessage, setUnauthorizedHandler } from "./client";

export const api = { ...accounts, ...catalogue, ...admin, ...rooms, ...phoneUpload };
