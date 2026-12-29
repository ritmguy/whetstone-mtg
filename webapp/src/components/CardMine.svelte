<!--
  CardMine -- what you have of a card, where it's banned, and what it costs.
  Shared by the Cards page's pinned card and the card viewer on a phone.

  Props
    mine      `mine` from /api/card/{id}
    children  optional, between what you have and the prices: the pinned
              card's Add button, which the printings pushed off a laptop screen
-->
<script lang="ts">
  import type { Snippet } from 'svelte'
  import { link } from '../lib/router.svelte'
  import { money } from '../lib/money.svelte'
  import type { CardMine } from '../lib/types'

  let { mine, children }: { mine: CardMine; children?: Snippet } = $props()

  const FEW = 4
  let all = $state(false)
  const shown = $derived(all ? mine.printings : mine.printings.slice(0, FEW))
  // Legal is the usual answer and nine of them is a table, so only the
  // surprises are said: a ban, or a card legal nowhere.
  const banned = $derived(mine.legal.filter(l => l.status === 'banned').map(l => l.name))
  const nowhere = $derived(mine.legal.every(l => l.status === 'not_legal'))
</script>

<p class="cpown">
  {#if mine.own}<b>You own {mine.own}</b>{:else}Not in your collection{/if}{#each mine.decks as d, i (d.id)}{i ? ', ' : mine.own ? ', ' : ', but '}{d.quantity} in <a
    href="/deck/{d.id}" use:link>{d.name}</a>{/each}
</p>
{#if banned.length}<p class="cpban">Banned in {banned.join(', ')}</p>
{:else if nowhere}<p class="cpban">Not legal in any format here</p>{/if}

{@render children?.()}

{#if mine.printings.length}
  <ul class="cpprints">
    {#each shown as p (p.scryfall_id)}
      <li>
        <span class="cpset">{p.set_name}{#if p.year && !p.set_name?.includes(p.year)}{' '}<span class="cpyear">{p.year}</span>{/if}{#if p.own}{' '}<b class="cphave">own {p.own}</b>{/if}
          {#if !p.playable}<span class="cpnote">not legal to play</span>{/if}</span>
        <span class="cpprice">{p.price !== null ? money(p.price) : p.foil !== null ? '' : '—'}{#if p.foil !== null}<span
          class="cpfoil">foil {money(p.foil)}</span>{/if}</span>
      </li>
    {/each}
  </ul>
  {#if mine.printings.length > FEW}
    <button class="cpmore" type="button" aria-expanded={all} onclick={() => (all = !all)}>
      {all ? 'Fewer printings' : `All ${mine.printings.length} printings`}</button>
  {/if}
{/if}
