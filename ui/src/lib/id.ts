// crypto.randomUUID only exists in secure contexts (HTTPS or localhost), and a deployment without a
// domain is plain HTTP. crypto.getRandomValues works everywhere.
export function randomHex(length: number): string {
  const bytes = crypto.getRandomValues(new Uint8Array(Math.ceil(length / 2)))
  return Array.from(bytes, (b) => b.toString(16).padStart(2, "0"))
    .join("")
    .slice(0, length)
}
