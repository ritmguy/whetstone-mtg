# Changelog

What changed in each release, and what to do about it if you already run
Whetstone. New installs need nothing from here: follow the
[install guide](docs/install.md).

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
