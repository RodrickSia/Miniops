// After a deploy, a tab opened on the previous build asks for code-split files that no longer exist.
// Reloading picks up the new build. Reload at most once every 10 seconds, so a file that is really
// missing shows an error instead of reloading forever.
const KEY = "mb:reloaded-for-new-build"

export function isStaleBuildError(error: unknown): boolean {
  return (
    error instanceof Error &&
    /dynamically imported module|Importing a module script failed|Unable to preload CSS/i.test(
      error.message
    )
  )
}

export function reloadForNewBuild(): boolean {
  const last = Number(sessionStorage.getItem(KEY) ?? 0)
  if (Date.now() - last < 10_000) return false
  sessionStorage.setItem(KEY, String(Date.now()))
  window.location.reload()
  return true
}
