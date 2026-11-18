import { useEffect, useRef } from "react"
import {
  autocompletion,
  closeBrackets,
  closeBracketsKeymap,
  completionKeymap,
  startCompletion,
  type CompletionContext,
  type CompletionResult,
} from "@codemirror/autocomplete"
import {
  defaultKeymap,
  history,
  historyKeymap,
  indentLess,
  indentMore,
  toggleComment,
} from "@codemirror/commands"
import { markdown } from "@codemirror/lang-markdown"
import { python } from "@codemirror/lang-python"
import {
  bracketMatching,
  HighlightStyle,
  indentOnInput,
  indentUnit,
  syntaxHighlighting,
} from "@codemirror/language"
import { highlightSelectionMatches, searchKeymap } from "@codemirror/search"
import { Compartment, EditorState, Prec } from "@codemirror/state"
import {
  drawSelection,
  EditorView,
  highlightActiveLine,
  keymap,
  placeholder as placeholderExt,
} from "@codemirror/view"
import { tags as t } from "@lezer/highlight"

/** Syntax colours come from CSS variables, so light and dark themes need no second style. */
const highlight = HighlightStyle.define([
  {
    tag: [
      t.keyword,
      t.controlKeyword,
      t.operatorKeyword,
      t.definitionKeyword,
      t.moduleKeyword,
    ],
    color: "var(--chart-3)",
  },
  { tag: [t.string, t.special(t.string), t.regexp], color: "var(--success)" },
  { tag: [t.number, t.bool, t.null, t.atom], color: "var(--warning)" },
  {
    tag: [t.comment, t.lineComment, t.blockComment],
    color: "var(--muted-foreground)",
    fontStyle: "italic",
  },
  {
    tag: [t.function(t.variableName), t.function(t.propertyName)],
    color: "var(--primary)",
  },
  {
    tag: [
      t.definition(t.variableName),
      t.definition(t.function(t.variableName)),
      t.className,
      t.definition(t.className),
    ],
    color: "var(--running)",
    fontWeight: "500",
  },
  {
    tag: [t.standard(t.variableName), t.self, t.typeName],
    color: "var(--running)",
  },
  {
    tag: [t.meta, t.annotation, t.processingInstruction],
    color: "var(--chart-4)",
  },
  { tag: [t.heading], fontWeight: "600", color: "var(--foreground)" },
  { tag: [t.emphasis], fontStyle: "italic" },
  { tag: [t.strong], fontWeight: "600" },
  {
    tag: [t.link, t.url],
    color: "var(--primary)",
    textDecoration: "underline",
  },
  { tag: [t.invalid], color: "var(--destructive)" },
])

const theme = EditorView.theme({
  "&": {
    fontSize: "12.5px",
    backgroundColor: "transparent",
    color: "var(--foreground)",
  },
  "&.cm-focused": { outline: "none" },
  ".cm-scroller": {
    fontFamily: "var(--font-mono)",
    lineHeight: "1.65",
    overflowX: "auto",
  },
  ".cm-content": { padding: "8px 0", caretColor: "var(--primary)" },
  ".cm-line": { padding: "0 12px" },
  ".cm-cursor": { borderLeftColor: "var(--primary)", borderLeftWidth: "2px" },
  ".cm-activeLine": {
    backgroundColor: "color-mix(in oklch, var(--primary) 5%, transparent)",
  },
  "&:not(.cm-focused) .cm-activeLine": { backgroundColor: "transparent" },
  ".cm-selectionBackground, &.cm-focused .cm-selectionBackground, ::selection":
    {
      backgroundColor:
        "color-mix(in oklch, var(--primary) 20%, transparent) !important",
    },
  ".cm-matchingBracket": {
    backgroundColor: "color-mix(in oklch, var(--primary) 16%, transparent)",
    outline: "none",
  },
  ".cm-selectionMatch": {
    backgroundColor: "color-mix(in oklch, var(--warning) 20%, transparent)",
  },
  ".cm-placeholder": { color: "var(--muted-foreground)", fontStyle: "normal" },
  ".cm-tooltip": {
    border: "1px solid var(--border)",
    backgroundColor: "var(--popover)",
    color: "var(--popover-foreground)",
    borderRadius: "6px",
    boxShadow: "0 8px 24px -12px rgb(0 0 0 / 0.25)",
    overflow: "hidden",
  },
  ".cm-tooltip-autocomplete > ul": {
    fontFamily: "var(--font-mono)",
    fontSize: "12px",
    maxHeight: "16rem",
  },
  ".cm-tooltip-autocomplete > ul > li": { padding: "2px 10px" },
  ".cm-tooltip-autocomplete > ul > li[aria-selected]": {
    backgroundColor: "var(--accent)",
    color: "var(--accent-foreground)",
  },
  ".cm-panels": {
    backgroundColor: "var(--muted)",
    color: "var(--foreground)",
    fontSize: "12px",
  },
})

export interface EditorCommands {
  onChange: (value: string) => void
  onRun: (mode: "stay" | "advance" | "insert") => void
  onEscape: () => void
  onFocus: () => void
  onNavigate: (direction: -1 | 1) => void
  onSave: () => void
  complete?: (
    code: string,
    pos: number
  ) => Promise<{ matches: string[]; start: number; end: number } | null>
}

/**
 * One CodeMirror view per cell. Handlers are read through a ref so the editor is created once and never
 * re-created on re-render (which would lose cursor and undo history).
 */
export function CodeEditor({
  value,
  language,
  autoFocus,
  commands,
  placeholder,
}: {
  value: string
  language: "python" | "markdown"
  autoFocus: boolean
  commands: EditorCommands
  placeholder?: string
}) {
  const host = useRef<HTMLDivElement>(null)
  const view = useRef<EditorView | null>(null)
  const handlers = useRef(commands)
  const languageConf = useRef(new Compartment())

  useEffect(() => {
    handlers.current = commands
  })

  useEffect(() => {
    if (!host.current) return
    const kernelCompletion = async (
      ctx: CompletionContext
    ): Promise<CompletionResult | null> => {
      const complete = handlers.current.complete
      if (!complete) return null
      const word = ctx.matchBefore(/[\w.]*/)
      if (!ctx.explicit && (!word || word.from === word.to)) return null
      const reply = await complete(ctx.state.doc.toString(), ctx.pos)
      if (!reply || reply.matches.length === 0) return null
      return {
        from: reply.start,
        to: reply.end,
        options: reply.matches.slice(0, 200).map((label) => ({
          label,
          type: label.endsWith("(") ? "function" : "variable",
        })),
        validFor: /^[\w]*$/,
      }
    }
    const runKeys = Prec.highest(
      keymap.of([
        {
          key: "Shift-Enter",
          run: () => (handlers.current.onRun("advance"), true),
        },
        { key: "Mod-Enter", run: () => (handlers.current.onRun("stay"), true) },
        {
          key: "Alt-Enter",
          run: () => (handlers.current.onRun("insert"), true),
        },
        { key: "Escape", run: () => (handlers.current.onEscape(), true) },
        {
          key: "Mod-s",
          run: () => (handlers.current.onSave(), true),
          preventDefault: true,
        },
        { key: "Mod-/", run: toggleComment },
        {
          key: "Tab",
          run: (v) => {
            const { from, to } = v.state.selection.main
            const before = v.state.sliceDoc(Math.max(0, from - 1), from)
            if (
              from === to &&
              /[\w.]/.test(before) &&
              handlers.current.complete
            )
              return startCompletion(v)
            return indentMore(v)
          },
        },
        { key: "Shift-Tab", run: indentLess },
        {
          key: "ArrowUp",
          run: (v) => {
            const line = v.state.doc.lineAt(v.state.selection.main.head)
            if (line.number !== 1 || !v.state.selection.main.empty) return false
            handlers.current.onNavigate(-1)
            return true
          },
        },
        {
          key: "ArrowDown",
          run: (v) => {
            const line = v.state.doc.lineAt(v.state.selection.main.head)
            if (
              line.number !== v.state.doc.lines ||
              !v.state.selection.main.empty
            )
              return false
            handlers.current.onNavigate(1)
            return true
          },
        },
      ])
    )
    const state = EditorState.create({
      doc: value,
      extensions: [
        runKeys,
        history(),
        drawSelection(),
        indentOnInput(),
        indentUnit.of("    "),
        bracketMatching(),
        closeBrackets(),
        highlightActiveLine(),
        highlightSelectionMatches(),
        autocompletion({
          override: [kernelCompletion],
          activateOnTyping: false,
          icons: false,
        }),
        keymap.of([
          ...closeBracketsKeymap,
          ...defaultKeymap,
          ...historyKeymap,
          ...completionKeymap,
          ...searchKeymap,
        ]),
        languageConf.current.of(language === "python" ? python() : markdown()),
        syntaxHighlighting(highlight),
        theme,
        EditorView.lineWrapping,
        placeholder ? placeholderExt(placeholder) : [],
        EditorView.updateListener.of((update) => {
          if (update.docChanged)
            handlers.current.onChange(update.state.doc.toString())
          if (update.focusChanged && update.view.hasFocus)
            handlers.current.onFocus()
        }),
      ],
    })
    const editor = new EditorView({ state, parent: host.current })
    view.current = editor
    if (autoFocus) {
      editor.focus()
      editor.dispatch({ selection: { anchor: editor.state.doc.length } })
    }
    return () => {
      editor.destroy()
      view.current = null
    }
    // The editor is created once per cell; value/language changes are applied below.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  // external changes (load, undo of delete) replace the document
  useEffect(() => {
    const editor = view.current
    if (editor && editor.state.doc.toString() !== value) {
      editor.dispatch({
        changes: { from: 0, to: editor.state.doc.length, insert: value },
      })
    }
  }, [value])

  useEffect(() => {
    view.current?.dispatch({
      effects: languageConf.current.reconfigure(
        language === "python" ? python() : markdown()
      ),
    })
  }, [language])

  useEffect(() => {
    if (autoFocus && view.current && !view.current.hasFocus)
      view.current.focus()
  }, [autoFocus])

  return <div ref={host} className="min-w-0" />
}
