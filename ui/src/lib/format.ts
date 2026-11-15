const rtf = new Intl.RelativeTimeFormat("en", { numeric: "auto" })
const dateFmt = new Intl.DateTimeFormat("en", {
  dateStyle: "medium",
  timeStyle: "short",
})

export function toDate(value: string | number | null | undefined): Date | null {
  if (value === null || value === undefined || value === "") return null
  const d = typeof value === "number" ? new Date(value) : new Date(value)
  return Number.isNaN(d.getTime()) ? null : d
}

export function timeAgo(value: string | number | null | undefined): string {
  const d = toDate(value)
  if (!d) return "—"
  const seconds = Math.round((d.getTime() - Date.now()) / 1000)
  const abs = Math.abs(seconds)
  if (abs < 45) return "just now"
  if (abs < 3600) return rtf.format(Math.round(seconds / 60), "minute")
  if (abs < 86_400) return rtf.format(Math.round(seconds / 3600), "hour")
  if (abs < 30 * 86_400) return rtf.format(Math.round(seconds / 86_400), "day")
  return dateFmt.format(d)
}

export function formatDate(value: string | number | null | undefined): string {
  const d = toDate(value)
  return d ? dateFmt.format(d) : "—"
}

export function duration(
  start: string | number | null | undefined,
  end?: string | number | null
): string {
  const s = toDate(start)
  if (!s) return "—"
  const e = toDate(end) ?? new Date()
  let secs = Math.max(0, Math.round((e.getTime() - s.getTime()) / 1000))
  const h = Math.floor(secs / 3600)
  secs -= h * 3600
  const m = Math.floor(secs / 60)
  secs -= m * 60
  if (h) return `${h}h ${m}m`
  if (m) return `${m}m ${secs}s`
  return `${secs}s`
}

export function bytes(n: number | null | undefined): string {
  if (n === null || n === undefined) return "—"
  const units = ["B", "KB", "MB", "GB", "TB"]
  let value = n
  let i = 0
  while (value >= 1024 && i < units.length - 1) {
    value /= 1024
    i += 1
  }
  return `${value < 10 && i > 0 ? value.toFixed(1) : Math.round(value)} ${units[i]}`
}

export function metric(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—"
  if (Number.isInteger(value)) return value.toLocaleString("en")
  const abs = Math.abs(value)
  if (abs !== 0 && (abs < 0.001 || abs >= 1e6)) return value.toExponential(3)
  return value
    .toFixed(abs < 1 ? 4 : 3)
    .replace(/0+$/, "")
    .replace(/\.$/, "")
}

export const shortId = (id: string | null | undefined) =>
  id ? id.replace(/-/g, "").slice(0, 8) : "—"

export const plural = (n: number, word: string, many = `${word}s`) =>
  `${n.toLocaleString("en")} ${n === 1 ? word : many}`

/** "Demo User" -> "DU", "ron" -> "RO": two letters for an avatar. */
export function initials(name: string): string {
  const words = name
    .trim()
    .split(/[\s._-]+/)
    .filter(Boolean)
  if (words.length >= 2) return (words[0][0] + words[1][0]).toUpperCase()
  return (words[0] ?? "?").slice(0, 2).toUpperCase()
}

/** Like JSON.stringify(value, null, 2), but short arrays of plain values stay on one line,
 * so a dataframe row reads as [35, 93.02, 2, "year"] rather than six lines. */
export function prettyJson(value: unknown, width = 100): string {
  const walk = (v: unknown, pad: string): string => {
    if (v === null || typeof v !== "object") return JSON.stringify(v) ?? "null"
    const inner = `${pad}  `
    if (Array.isArray(v)) {
      if (v.length === 0) return "[]"
      if (v.every((x) => x === null || typeof x !== "object")) {
        const line = `[${v.map((x) => JSON.stringify(x) ?? "null").join(", ")}]`
        if (line.length + pad.length <= width) return line
      }
      return `[\n${v.map((x) => inner + walk(x, inner)).join(",\n")}\n${pad}]`
    }
    const entries = Object.entries(v)
    if (entries.length === 0) return "{}"
    return `{\n${entries.map(([k, x]) => `${inner}${JSON.stringify(k)}: ${walk(x, inner)}`).join(",\n")}\n${pad}}`
  }
  return walk(value, "")
}
