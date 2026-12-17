const LOCALE = 'es-ES'

// The holder's name repeats across accounts: the IBAN's last digits tell them
// apart
export function accountLabel(account: {
  id: number
  name: string | null
  iban: string | null
}): string {
  if (account.iban) {
    return `Cuenta ···${account.iban.slice(-4)}`
  }
  return account.name ?? `Cuenta ${account.id}`
}

const moneyFormats = new Map<string, Intl.NumberFormat>()

function moneyFormat(currency: string): Intl.NumberFormat {
  let format = moneyFormats.get(currency)
  if (format === undefined) {
    format = new Intl.NumberFormat(LOCALE, {
      style: 'currency',
      currency,
      useGrouping: 'always',
    })
    moneyFormats.set(currency, format)
  }
  return format
}

// The API sends amounts as decimal strings
export function formatMoney(amount: string | number, currency = 'EUR'): string {
  return moneyFormat(currency).format(Number(amount))
}

const percentFormat = new Intl.NumberFormat(LOCALE, {
  style: 'percent',
  maximumFractionDigits: 0,
})

export function formatPercent(ratio: string | number): string {
  return percentFormat.format(Number(ratio))
}

const dateFormat = new Intl.DateTimeFormat(LOCALE, {
  day: 'numeric',
  month: 'short',
  year: 'numeric',
  timeZone: 'UTC',
})

// Calendar dates (YYYY-MM-DD), not instants: format them in UTC
export function formatDate(isoDate: string | null | undefined): string {
  if (!isoDate) {
    return '—'
  }
  return dateFormat.format(new Date(`${isoDate}T00:00:00Z`))
}

const dateTimeFormat = new Intl.DateTimeFormat(LOCALE, {
  dateStyle: 'medium',
  timeStyle: 'short',
})

export function formatDateTime(isoDateTime: string | null | undefined): string {
  if (!isoDateTime) {
    return '—'
  }
  return dateTimeFormat.format(new Date(isoDateTime))
}

// Months travel as YYYY-MM
export type Month = string

export function monthOf(date: Date): Month {
  const month = String(date.getMonth() + 1).padStart(2, '0')
  return `${date.getFullYear()}-${month}`
}

export function currentMonth(): Month {
  return monthOf(new Date())
}

export function addMonths(month: Month, count: number): Month {
  const [year, monthNumber] = month.split('-').map(Number)
  return monthOf(new Date(year, monthNumber - 1 + count, 1))
}

const monthFormats = {
  long: new Intl.DateTimeFormat(LOCALE, {
    month: 'long',
    year: 'numeric',
    timeZone: 'UTC',
  }),
  short: new Intl.DateTimeFormat(LOCALE, {
    month: 'short',
    year: '2-digit',
    timeZone: 'UTC',
  }),
}

export function formatMonth(
  month: Month,
  style: keyof typeof monthFormats = 'long',
): string {
  const [year, monthNumber] = month.split('-').map(Number)
  return monthFormats[style].format(
    new Date(Date.UTC(year, monthNumber - 1, 1)),
  )
}
