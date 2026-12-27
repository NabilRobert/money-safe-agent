// The screen's text, in one message file per language (vue-i18n). English only for now; a
// language is one more file with the same keys. tests/i18n_keys.test.ts checks that every
// key the code uses exists, since t() takes any string.
import { createI18n } from 'vue-i18n'
import en from './en'

export const i18n = createI18n({
  legacy: false,
  locale: 'en',
  fallbackLocale: 'en',
  messages: { en },
})
