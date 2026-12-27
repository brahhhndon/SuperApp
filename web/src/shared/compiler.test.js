// @vitest-environment node
/**
 * React Compiler memoizes what it compiles and passes over the rest without a word: the build is
 * green either way and only the redraws come back. Under Babel 8 it passed over every function with
 * a default argument, 77 of them, Sheet and the section tabs included (facebook/react#36868), so
 * @babel/core stays on 7.29 until the compiler reads Babel 8.
 *
 * Not a total: that moves with every new component, and a `try … finally` is still passed over.
 */
import { transformAsync } from '@babel/core';
import compiler from 'babel-plugin-react-compiler';
import { readFileSync, readdirSync } from 'node:fs';
import { dirname, join, relative, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { beforeAll, describe, expect, it } from 'vitest';

const SRC = resolve(dirname(fileURLToPath(import.meta.url)), '..');

// Shared parts on most screens: one of these redrawing too often is felt everywhere.
const MUST_COMPILE = ['shared/Sheet.jsx: Sheet', 'shared/ListDetail.jsx: ListDetail', 'shared/SectionTabs.jsx: SectionTabs'];

describe('React Compiler', () => {
  const compiled = [];
  const passedOver = [];

  beforeAll(async () => {
    const files = readdirSync(SRC, { recursive: true, encoding: 'utf8' })
      .filter((file) => /\.jsx?$/.test(file) && !/\.test\.jsx?$/.test(file) && !/(^|\/)test-[^/]*$/.test(file));
    for (const file of files) {
      const path = join(SRC, file);
      const logEvent = (_, event) => {
        const at = `${relative(SRC, path)}: `;
        if (event.kind === 'CompileSuccess') compiled.push(at + event.fnName);
        else if (event.kind === 'CompileError') passedOver.push(at + JSON.stringify(event.detail?.options ?? event.detail));
      };
      await transformAsync(readFileSync(path, 'utf8'), {
        filename: path, babelrc: false, configFile: false, code: false,
        parserOpts: { plugins: ['jsx'] },
        plugins: [[compiler, { logger: { logEvent } }]],
      });
    }
  }, 60_000);

  it('reads default arguments, which it cannot under Babel 8', () => {
    expect(compiled.length, 'functions compiled').toBeGreaterThan(0);
    expect(passedOver.filter((why) => why.includes('AssignmentPattern'))).toEqual([]);
  });

  it.each(MUST_COMPILE)('compiles %s', (name) => {
    expect(compiled, passedOver.filter((why) => why.startsWith(name.split(':')[0])).join('\n')).toContain(name);
  });
});
