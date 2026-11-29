import { dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import { FlatCompat } from '@eslint/eslintrc';

const compat = new FlatCompat({
  baseDirectory: dirname(fileURLToPath(import.meta.url)),
});

const config = [
  {
    ignores: ['node_modules/**', '.next/**', 'out/**', 'next-env.d.ts', 'eslint.config.mjs', 'postcss.config.mjs'],
  },
  ...compat.extends('next/core-web-vitals', 'next/typescript'),
];

export default config;
