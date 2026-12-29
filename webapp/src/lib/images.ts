// What happens when a card picture does not load, for every page at once.
//
//   1. Scryfall, straight from the browser: every `src` in the app.
//   2. `/api/card-image/...`: our server asks the Scryfall servers other
//      regions are given (decksmith/images.py).
//   3. A blank: `.noimg`, which app.css turns into a plain tile or removes.
//
// One listener rather than an `onerror` on each <img>: there are eight in six
// files, and the ninth would be forgotten. Image errors do not bubble, so it
// listens in the capture phase.

const SCRYFALL = /^https:\/\/cards\.scryfall\.io\/(small|normal|large|art_crop)\/(front|back)\/\w\/\w\/([0-9a-f-]{36})\.jpg/
const RELAY = '/api/card-image/'
const BLANK = 'data:image/gif;base64,R0lGODlhAQABAAAAACH5BAEKAAEALAAAAAABAAEAAAICTAEAOw=='

export function watchImages() {
  document.addEventListener('error', e => {
    const img = e.target
    if (!(img instanceof HTMLImageElement)) return
    const m = SCRYFALL.exec(img.src)
    if (m) img.src = `${RELAY}${m[1]}/${m[2]}/${m[3]}`
    else if (new URL(img.src, location.href).pathname.startsWith(RELAY)) {
      img.classList.add('noimg')
      img.src = BLANK
    }
  }, true)
  // An <img> is reused when the pinned card changes, so a later picture that
  // does load has to undo the blank.
  document.addEventListener('load', e => {
    const img = e.target
    if (img instanceof HTMLImageElement && !img.src.startsWith('data:')) img.classList.remove('noimg')
  }, true)
}
