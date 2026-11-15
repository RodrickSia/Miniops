import { AnsiUp } from "ansi_up"

const ansi = new AnsiUp()
ansi.use_classes = true

/** Terminal colour codes to HTML spans (ansi-*-fg classes are styled in index.css). Escapes HTML. */
export function ansiToHtml(text: string): string {
  return ansi.ansi_to_html(text)
}
