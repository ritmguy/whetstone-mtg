<!--
  Phrase -- one editable phrase of the Cards page's sentence, and what it opens.

  Props
    text      the words, as they read in the sentence
    label     what the phrase chooses, for a screen reader ("Color")
    open      bindable; the page keeps at most one open
    wide      a wider panel, for the price chart
    children  the panel

  Esc and a press outside close it, and focus goes back to the phrase. On a
  phone the panel is fixed to the foot of the screen: hung from a phrase at the
  right edge of a 390px page it ran off the side.
-->
<script lang="ts">
  import type { Snippet } from 'svelte'

  let { text, label, open = $bindable(false), wide = false, children }: {
    text: string; label: string; open?: boolean; wide?: boolean; children: Snippet
  } = $props()

  let root = $state<HTMLElement | null>(null)
  let btn = $state<HTMLButtonElement | null>(null)
  let pop = $state<HTMLElement | null>(null)
  let shift = $state(0)

  // Keep the panel on the page: measured, because the phrase can sit anywhere
  // in a wrapped sentence.
  $effect(() => {
    if (!open || !pop || !root) return
    const el = pop, at = root
    const fit = () => {
      const over = at.getBoundingClientRect().left + el.offsetWidth + 12 - document.documentElement.clientWidth
      shift = over > 0 ? -over : 0
    }
    fit()
    // Again when it grows: "Choose a set" swaps in a wider list, which ran 43px
    // off a 1280px page.
    const ro = new ResizeObserver(fit)
    ro.observe(el)
    const first = pop.querySelector<HTMLElement>('[aria-pressed=true]') ?? pop.querySelector<HTMLElement>('input,button')
    first?.focus({ preventScroll: true })
    return () => ro.disconnect()
  })
  function outside(e: PointerEvent) {
    if (open && root && !root.contains(e.target as Node)) open = false
  }
  function key(e: KeyboardEvent) {
    if (open && e.key === 'Escape') { e.stopPropagation(); open = false; btn?.focus() }
  }
</script>

<svelte:window onpointerdown={outside} />
<!-- svelte-ignore a11y_no_static_element_interactions -->
<span class="phrase" bind:this={root} onkeydown={key}><button class="ph" type="button"
  bind:this={btn} aria-expanded={open} aria-label="{label}: {text}"
  onclick={() => (open = !open)}>{text}</button>{#if open}<div class="phpop" class:wide
    role="group" aria-label={label} bind:this={pop} style="--shift:{shift}px">{@render children()}</div>{/if}</span>
