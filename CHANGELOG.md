# Changelog

What changed in each release, and what to do about it if you already run
Whetstone. New installs need nothing from here: follow the
[install guide](docs/install.md).

## v1.1.0 (2026-12-29)

Search every Magic card, price it and add it to a deck, and import your own
collection.

### If you already run it

```sh
git pull
docker compose build --pull --no-cache web
docker compose up -d web cron
```

The longer build line matters this once: it fetches system security fixes that
an ordinary rebuild leaves out. The database doesn't change. The web app uses
roughly 100-160 MB more memory, because it keeps every card ready to search.

### Added

- **Cards: every card, owned or not.** Search by name or by what a card does,
  filter it, see what it costs and add it to a deck. It takes Card data's place
  in the menu; Card data is linked at the foot of the page.
- **Members can import their own collection** on that page, from a ManaBox CSV.
  An import replaces the collection. The command line's still adds to it.
  Neither counts cards on ManaBox lists, which are for cards you want.
- **Card pictures survive a Scryfall outage.** If a browser can't load one,
  Whetstone fetches it from another of Scryfall's servers and keeps a copy in
  `data/images` (about 1 GB at most). If that fails too, you see a plain tile
  or the card's name, not a broken-picture icon.

### Security

- Requests have a size limit. One oversized sign-in request could use hundreds
  of megabytes of memory.
- Password guesses sent at the same moment can no longer slip past the lock.
- The API's own documentation pages are no longer served.
- Build tools updated (`vite`, `devalue`, `source-map-js`).

### Fixed

- **Prices skip copies you can't play with.** "Cheapest" could be a
  gold-bordered tournament souvenir, a Collectors' Edition or an oversized card.
  About 240 cards cost more than Whetstone said, a few by a lot, and three Moxen
  now show no dollar price because only souvenir copies have one.

### Changed

- **Sideboard: "winning records" is now "top-8 matches won".** The old column
  mostly showed how many of a deck's lists came from Leagues. The new one is the
  match win rate in Challenge top 8s, with a give-or-take. "In winning decks" is
  now "in top 8s".

## v1.0.0 (2026-12-22)

The first tagged release. Whetstone is a self-hosted deck analyser for Magic:
The Gathering. It measures Commander, Modern, Standard and Historic decks
against real ones and says what it found in plain words. An optional AI advisor
explains the numbers.

### If you already run it

```sh
git pull
docker compose build web
docker compose run --rm decksmith annotations import /data/annotations.json.gz
docker compose up -d web cron
```

The third line loads the new card roles, at no cost. Keep the order: the app
re-checks your saved decks when it restarts, so the roles should be in first.

### New since the repository went public

- **Card roles for Arena and Alchemy cards.** 687 Arena-legal cards had no role
  (ramp, removal, card advantage and so on), so Historic decks running them were
  under-counted. They have roles now, as do 9 Dune cards from November's Secret
  Lair. Roles on Alchemy-only mechanics such as conjure, seek and perpetual are
  not yet scored against a hand-labelled set.
- **Old card downloads are cleaned up.** Each nightly refresh adds about 107 MB
  to `data/raw`, and nothing used to delete it. Once a new Scryfall file has
  loaded, the older ones of its kind are now deleted. The first refresh after
  you update clears the backlog, which was 7.5 GB on one install.
