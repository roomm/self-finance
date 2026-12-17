// Full page navigation (e.g. to the bank), kept apart so tests can mock it
export function redirectTo(url: string): void {
  window.location.assign(url)
}
