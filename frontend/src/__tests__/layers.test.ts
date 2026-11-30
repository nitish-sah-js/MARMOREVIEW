/**
 * The layers of the browser's code, held by a test:
 *
 *   pages/, components/   render what they are given, and say what the person did
 *   hooks/                read and change the server's data, and hold the state it feeds
 *   lib/                  pure logic: no React, nothing asked of the server
 *   api/                  how a request is made
 *
 * A page that calls the API itself is how three of them grew to 800 lines: the request,
 * the state it fills, the error it may give and the markup all in one function. A page
 * or a component may name the API's *types*; the calls are a hook's.
 */
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative, resolve } from "node:path";

import { describe, expect, it } from "vitest";

const SRC = resolve(process.cwd(), "src");

function files(dir: string): string[] {
  const out: string[] = [];
  for (const name of readdirSync(join(SRC, dir))) {
    const path = join(SRC, dir, name);
    if (statSync(path).isDirectory()) out.push(...files(join(dir, name)));
    else if (/\.(ts|tsx)$/.test(name)) out.push(path);
  }
  return out;
}

/** The names a file imports as values (not `import type`, not `type X`) from a module. */
export function valueImports(source: string, module: RegExp): string[] {
  const found: string[] = [];
  const statement = /import\s+(type\s+)?(?:(\w+)\s*,?\s*)?(?:\{([^}]*)\})?\s*from\s*["']([^"']+)["']/g;
  for (const m of source.matchAll(statement)) {
    const [, typeOnly, whole, named, from] = m;
    if (typeOnly || !module.test(from)) continue;
    if (whole) found.push(whole);
    for (const part of (named ?? "").split(",")) {
      const name = part.trim();
      if (name && !name.startsWith("type ")) found.push(name.split(/\s+as\s+/)[0]);
    }
  }
  return found;
}

const name = (path: string) => relative(SRC, path).replace(/\\/g, "/");

describe("the check itself", () => {
  it("tells a call from a type", () => {
    const source = [
      'import { api, type Marble, ApiError as Failed } from "../api";',
      'import type { Room } from "../api";',
      'import { useState } from "react";',
    ].join("\n");
    expect(valueImports(source, /^\.\.\/api$/)).toEqual(["api", "ApiError"]);
    expect(valueImports(source, /^react$/)).toEqual(["useState"]);
  });
});

describe("the layers", () => {
  it("found the files", () => {
    expect(files("pages").length).toBeGreaterThanOrEqual(6);
    expect(files("components").length).toBeGreaterThanOrEqual(8);
    expect(files("lib").length).toBeGreaterThanOrEqual(10);
  });

  it("keeps the calls to the server out of the pages and the components", () => {
    const calling = [...files("pages"), ...files("components")]
      .map((path) => ({ file: name(path), names: valueImports(readFileSync(path, "utf-8"), /^(\.\.\/)+api(\/.*)?$/) }))
      // ApiError is the failure a call throws, not a call: a page may tell a 401 from a 403 by it
      .map((f) => ({ ...f, names: f.names.filter((n) => n !== "ApiError") }))
      .filter((f) => f.names.length)
      .map((f) => `${f.file}: ${f.names.join(", ")}`);
    expect(calling).toEqual([]);
  });

  it("keeps React out of the pure logic", () => {
    const reacting = files("lib")
      .filter((path) => valueImports(readFileSync(path, "utf-8"), /^react(-dom)?(\/.*)?$/).length)
      .map(name);
    expect(reacting).toEqual([]);
  });

  it("keeps the pages small enough to read", () => {
    const long = files("pages")
      .map((path) => ({ file: name(path), lines: readFileSync(path, "utf-8").split("\n").length }))
      .filter((f) => f.lines > 500)
      .map((f) => `${f.file}: ${f.lines} lines`);
    expect(long).toEqual([]);
  });
});
