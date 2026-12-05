/** Same rules as the backend (services/phone.py): Pakistani mobiles in any common form, or +country code. */
export const PHONE_HELP = 'Use a mobile number like 0300 1234567, or +country code for other countries.'

export function validatePhone(raw: string): { ok: true; value: string } | { ok: false; error: string } {
  const s = raw.trim()
  if (!s) return { ok: false, error: 'Enter a phone number.' }
  if (/[^\d\s+\-().]/.test(s)) return { ok: false, error: 'Only digits, spaces, dashes and a leading + are allowed.' }
  if ((s.match(/\+/g) ?? []).length > 1 || (s.includes('+') && !s.startsWith('+'))) return { ok: false, error: 'Put + only at the start.' }
  let d = s.replace(/\D/g, '')
  let plus = s.startsWith('+')
  if (d.startsWith('00')) { d = d.slice(2); plus = true }
  if (d.startsWith('03') && d.length === 11) d = '92' + d.slice(1)
  else if (d.startsWith('3') && d.length === 10 && !plus) d = '92' + d
  if (d.startsWith('92')) {
    if (d.length !== 12 || d[2] !== '3') return { ok: false, error: 'Pakistani mobiles have 11 digits: 03XX XXXXXXX.' }
    return { ok: true, value: `+92-${d.slice(2, 5)}-${d.slice(5)}` }
  }
  if (d.startsWith('0')) return { ok: false, error: 'Local numbers must be mobiles (03XX XXXXXXX). Other countries: start with +.' }
  if (!plus) return { ok: false, error: 'Add the country code with +, e.g. +1 555 123 4567.' }
  if (d.length < 8 || d.length > 15) return { ok: false, error: 'International numbers have 8–15 digits.' }
  return { ok: true, value: '+' + d }
}

export function prettyPhone(p: string) {
  const d = p.replace(/\D/g, '')
  if (d.startsWith('92') && d.length === 12) return `+92 ${d.slice(2, 5)} ${d.slice(5)}`
  return d ? '+' + d : p
}
