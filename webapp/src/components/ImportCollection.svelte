<!--
  ImportCollection -- your cards, from another app's export (card-pool D2).

  It REPLACES the collection, so nothing is written until the reader has seen
  what changes: how many copies, what's new, and what would disappear by name.

  Props
    onClose   (imported) => void
-->
<script lang="ts">
  import { post } from '../lib/api'
  import type { CollectionChange } from '../lib/types'

  let { onClose }: { onClose: (imported: boolean) => void } = $props()

  let dlg = $state<HTMLDialogElement | null>(null)
  let csv = ''
  let file = $state('')
  let plan = $state<CollectionChange | null>(null)
  let busy = $state(false)
  let error = $state('')
  $effect(() => { if (dlg && !dlg.open) dlg.showModal() })

  const n = (v: number, one: string, many = one + 's') => `${v.toLocaleString()} ${v === 1 ? one : many}`

  async function send(confirm: boolean) {
    busy = true; error = ''
    try { plan = await post('/api/collection', { csv, confirm }) }
    catch (e: any) {
      error = e.status === 413 ? 'That file is too big. The limit is 4 MB, about 25,000 rows.'
        : String(e.message ?? e)
      if (!confirm) plan = null
    }
    busy = false
  }
  async function chose(e: Event) {
    const f = (e.target as HTMLInputElement).files?.[0]
    if (!f) return
    file = f.name; plan = null
    csv = await f.text()
    await send(false)
  }
</script>

<!-- svelte-ignore a11y_click_events_have_key_events -->
<!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
<dialog class="cmodal pickmodal" bind:this={dlg} aria-labelledby="ic-name"
        onclose={() => onClose(!!plan?.written)} onclick={e => { if (e.target === dlg && !busy) dlg?.close() }}>
  <div class="cmpanel">
    <header class="cmhead">
      <h2 class="cmname" id="ic-name">{plan?.written ? 'Collection imported' : 'Import your collection'}</h2>
      <button class="btn cmx" type="button" aria-label="Close" onclick={() => dlg?.close()}>×</button>
    </header>
    <div class="cmbody">
      {#if plan?.written}
        <p class="adnote" role="status">You have {n(plan.copies, 'card')}, {plan.cards.toLocaleString()} different.</p>
        <div class="adacts"><button class="btn primary" type="button" onclick={() => dlg?.close()}>Done</button></div>
      {:else}
        <!-- ManaBox's own words for where it is (its import/export guide,
             2026-12-29): "the top right menu in the collection tab". -->
        <ol class="icsteps">
          <li>In ManaBox, open the <b>Collection</b> tab.</li>
          <li>Open the menu at the top right and export the collection as a CSV.</li>
          <li>Save the file to this device, then choose it here.</li>
        </ol>
        <p class="adnote">CSVs from other apps work if they have a column of card names.
          <a href="/guide#cards-importing-your-collection" target="_blank" rel="noopener">More help</a></p>
        <label class="btn icfile">{file ? 'Choose another file' : 'Choose a file'}
          <input type="file" accept=".csv,text/csv,text/comma-separated-values,application/csv,application/vnd.ms-excel,text/plain" onchange={chose} disabled={busy} /></label>
        {#if busy && !plan}<p class="adnote" role="status">Reading {file}…</p>{/if}
        {#if error}<p class="aderr" role="alert">{error}</p>{/if}
        {#if plan}
          <div class="icplan">
            <p><b>{file}</b> has {n(plan.copies, 'card')}, {plan.cards.toLocaleString()} different.</p>
            {#if plan.copies_before}
              <p>It replaces the {n(plan.copies_before, 'card')} here now: {plan.new.toLocaleString()} new,
                {plan.changed.toLocaleString()} with a different count, {plan.gone.toLocaleString()} gone.</p>
              {#if plan.gone}<p class="icgone">Gone: {plan.gone_names.join(', ')}{plan.gone > plan.gone_names.length
                ? `, and ${(plan.gone - plan.gone_names.length).toLocaleString()} more` : ''}.</p>{/if}
            {/if}
            {#if plan.on_lists}<p>{n(plan.on_lists, 'card')} on your ManaBox lists {plan.on_lists === 1 ? "isn't" : "aren't"}
              counted, because lists are for cards you want.</p>{/if}
            {#if plan.unmatched}<p class="icgone">{n(plan.unmatched, "row isn't a card", "rows aren't cards")} Whetstone
              knows and will be left out: {plan.unmatched_names.filter(Boolean).slice(0, 8).join(', ')}{plan.unmatched > 8 ? '…' : ''}</p>{/if}
            <p>Your decks don't change.</p>
          </div>
          <div class="adacts">
            <button class="btn" type="button" onclick={() => dlg?.close()} disabled={busy}>Cancel</button>
            <button class="btn primary" type="button" onclick={() => send(true)} disabled={busy}>{busy
              ? 'Importing…' : plan.copies_before ? 'Replace my collection' : 'Import'}</button>
          </div>
        {/if}
      {/if}
    </div>
  </div>
</dialog>
