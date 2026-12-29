<!--
  AddToDeck -- which deck a card from the Cards page goes in.

  Props
    card      { oracle_id, name }
    onClose   (addedTo: name | null) => void
-->
<script lang="ts">
  import { get, post, formats, type Format } from '../lib/api'
  import { link } from '../lib/router.svelte'
  import State from './State.svelte'
  import type { DeckSummary } from '../lib/types'

  let { card, onClose }: { card: { oracle_id: string; name: string }
                           onClose: (added: boolean) => void } = $props()

  let decks = $state<DeckSummary[] | null>(null)
  let held = $state<Set<number>>(new Set())
  let fmts = $state<Format[]>([])
  let status = $state<Record<string, string>>({})
  let failed = $state(false)
  let busy = $state<number | null>(null)
  let done = $state<DeckSummary | null>(null)
  let error = $state('')
  let dlg = $state<HTMLDialogElement | null>(null)

  $effect(() => { if (dlg && !dlg.open) dlg.showModal() })
  function load() {
    failed = false
    Promise.all([get('/api/decks'), get(`/api/card/${card.oracle_id}`), formats()])
      .then(([d, c, f]) => {
        held = new Set(c.mine.held_by)
        status = Object.fromEntries(c.mine.legal.map((l: any) => [l.name, l.status]))
        fmts = f
        decks = d.decks
      }).catch(() => (failed = true))
  }
  load()

  const fmt = (d: DeckSummary) => fmts.find(f => f.key === d.format)
  // A singleton deck that has it is full of it; a 60-card deck may want more.
  const blocked = (d: DeckSummary) => held.has(d.id) && !!fmt(d)?.has_commander
  function about(d: DeckSummary) {
    const f = fmt(d)
    const bits = [f?.name ?? d.format, `${d.cards} cards`]
    if (d.brew_of) bits.push('brew')
    if (held.has(d.id)) bits.push('already in it')
    else if (f && status[f.name] && !['legal', 'restricted'].includes(status[f.name]))
      bits.push(`not legal in ${f.name}`)
    return bits.join(', ')
  }

  async function add(d: DeckSummary) {
    busy = d.id; error = ''
    try {
      await post(`/api/deck/${d.id}/cards?oracle_id=${encodeURIComponent(card.oracle_id)}`)
      done = d
    } catch (e: any) { error = String(e.message ?? e) }
    busy = null
  }
</script>

<!-- svelte-ignore a11y_click_events_have_key_events -->
<!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
<dialog class="cmodal pickmodal" bind:this={dlg} aria-labelledby="ad-name"
        onclose={() => onClose(!!done)} onclick={e => { if (e.target === dlg) dlg?.close() }}>
  <div class="cmpanel">
    <header class="cmhead">
      <h2 class="cmname" id="ad-name">{done ? 'Added' : `Add ${card.name}`}</h2>
      <button class="btn cmx" type="button" aria-label="Close" onclick={() => dlg?.close()}>×</button>
    </header>
    <div class="cmbody">
      {#if done}
        <p class="adnote" role="status">{card.name} is in {done.name}, which now has {done.cards + 1} cards.</p>
        <div class="adacts">
          <a class="btn" href="/deck/{done.id}" use:link>Open the deck</a>
          <button class="btn primary" type="button" onclick={() => dlg?.close()}>Keep looking</button>
        </div>
      {:else if failed}
        <State kind="failed" text="Couldn't fetch your decks." action={{ label: 'Try again', onclick: load }} />
      {:else if !decks}
        <State kind="loading" text="Fetching your decks…" />
      {:else if !decks.length}
        <State kind="empty" text="You have no decks yet." action={{ label: 'Start one in Brew', href: '/brew' }} />
      {:else}
        {#if error}<p class="aderr" role="alert">{error}</p>{/if}
        <ul class="adlist">
          {#each decks as d (d.id)}
            <li><button type="button" disabled={busy !== null || blocked(d)} onclick={() => add(d)}>
              <span class="adname">{d.name}</span>
              <span class="adabout">{busy === d.id ? 'Adding and checking the deck…' : about(d)}</span>
            </button></li>
          {/each}
        </ul>
      {/if}
    </div>
  </div>
</dialog>
