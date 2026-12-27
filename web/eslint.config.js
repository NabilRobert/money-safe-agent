// Lint rules: the recommended JavaScript, TypeScript and Vue sets, Prettier for
// layout, and the size limits from the workspace rules. Copied from Yosan
// (ava-pipeline web/, 3ac1f179) as it is.
import js from '@eslint/js'
import tseslint from 'typescript-eslint'
import vue from 'eslint-plugin-vue'
import prettier from 'eslint-config-prettier'
import globals from 'globals'

export default tseslint.config(
  { ignores: ['dist/', 'node_modules/'] },
  js.configs.recommended,
  ...tseslint.configs.recommended,
  ...vue.configs['flat/recommended'],
  {
    files: ['**/*.vue'],
    languageOptions: { parserOptions: { parser: tseslint.parser } },
  },
  prettier,
  {
    languageOptions: {
      ecmaVersion: 'latest',
      sourceType: 'module',
      globals: { ...globals.browser, ...globals.node },
    },
    rules: {
      // Size limits from the workspace rules (CLAUDE.md, "Keep it lean").
      complexity: ['error', 10],
      'max-depth': ['error', 3],
      'max-lines': ['error', { max: 300, skipBlankLines: true, skipComments: true }],
      'max-lines-per-function': ['error', { max: 40, skipBlankLines: true, skipComments: true }],
    },
  },
  {
    // A describe block grows with its specs; each spec inside is still short.
    files: ['tests/**'],
    rules: { 'max-lines-per-function': 'off' },
  },
)
