import { MONEY_CURRENCY, MONEY_LOCALE } from './locale'

const rupiah = new Intl.NumberFormat(MONEY_LOCALE, {
  style: 'currency',
  currency: MONEY_CURRENCY,
  maximumFractionDigits: 0,
})

export function formatMoney(amount: number): string {
  return rupiah.format(amount)
}
