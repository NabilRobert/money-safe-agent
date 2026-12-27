// Every mounted component gets the message files, and is unmounted when its test ends.
import { config, enableAutoUnmount } from '@vue/test-utils'
import { afterEach } from 'vitest'
import { i18n } from '@/i18n'

config.global.plugins = [i18n]
enableAutoUnmount(afterEach)
