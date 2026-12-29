import js from '@eslint/js'
import globals from 'globals'
import reactHooks from 'eslint-plugin-react-hooks'
import tseslint from 'typescript-eslint'

// Baseline (2026-12-26, ratchet lowered 2026-12-29): the rules set to 'warn'
// below have pre-existing violations in src/ and tests/; `npm run lint` uses
// --max-warnings as a ratchet so the count can only go down. Fix violations
// in a file when you touch it, then promote the rule back to 'error' once
// its count reaches zero. react-hooks/rules-of-hooks reached zero (the
// ImageStudio useReference/useInVideo callbacks were renamed) and is now an
// error. Largest remaining groups: react-hooks/exhaustive-deps,
// @typescript-eslint/no-unused-vars, @typescript-eslint/no-explicit-any,
// no-useless-assignment.
// @typescript-eslint/ban-ts-comment (2) is the @ts-nocheck at the top of
// workspaceController.ts and videoProjectController.ts; removing those
// exposes 869 strict errors, so they are documented debt, not an oversight.
const baselineWarnings = {
  '@typescript-eslint/ban-ts-comment': 'warn',
  '@typescript-eslint/no-explicit-any': 'warn',
  '@typescript-eslint/no-unused-vars': [
    'warn',
    { argsIgnorePattern: '^_', varsIgnorePattern: '^_' },
  ],
  'no-constant-condition': 'warn',
  'no-empty': 'warn',
  'no-extra-boolean-cast': 'warn',
  'no-useless-assignment': 'warn',
  'no-useless-escape': 'warn',
  'prefer-const': 'warn',
  'react-hooks/exhaustive-deps': 'warn',
  'react-hooks/rules-of-hooks': 'error',
}

export default tseslint.config(
  {
    ignores: ['dist/**', 'coverage/**', 'node_modules/**'],
  },
  js.configs.recommended,
  ...tseslint.configs.recommended,
  {
    files: ['src/**/*.{ts,tsx}'],
    languageOptions: {
      ecmaVersion: 2023,
      globals: globals.browser,
    },
    plugins: {
      'react-hooks': reactHooks,
    },
    rules: baselineWarnings,
  },
  {
    files: ['tests/**/*.{ts,tsx}'],
    languageOptions: {
      ecmaVersion: 2023,
      globals: { ...globals.browser, ...globals.node },
    },
    plugins: {
      'react-hooks': reactHooks,
    },
    rules: baselineWarnings,
  },
  {
    files: ['*.config.{ts,js}', 'scripts/**/*.mjs'],
    languageOptions: {
      ecmaVersion: 2023,
      globals: globals.node,
    },
    rules: {
      '@typescript-eslint/no-unused-vars':
        baselineWarnings['@typescript-eslint/no-unused-vars'],
    },
  },
)
