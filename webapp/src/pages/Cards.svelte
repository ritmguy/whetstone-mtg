<!--
  Cards -- every card, yours or not (plans/card-pool.md).

  One search box does both jobs (D5): a name finds the card and shows what it
  does, and a description finds the name. The filters are a sentence (D8), each
  phrase opening what changes it, so the page always says what it is showing.

  The address holds the search and the filters, so a list can be bookmarked,
  shared and gone Back to. List or pictures is the reader's habit, not the
  list's, so it lives in this browser.

  Wide, the card you're on is pinned beside the list (D10); on a phone a row
  opens the card viewer, the same one the deck page uses.
-->
<script lang="ts">
  import { untrack } from 'svelte'
  import { formats, get, type Format } from '../lib/api'
  import { link, route, setParams } from '../lib/router.svelte'
  import { money } from '../lib/money.svelte'
  import { roleName } from '../lib/roles'
  import { COLORS, KINDS, OWNED, ROLES, SORTS, cap, capWords, colorWords, roleWords } from '../lib/cardpool'
  import AddToDeck from '../components/AddToDeck.svelte'
  import CardMine from '../components/CardMine.svelte'
  import CardModal from '../components/CardModal.svelte'
  import ImportCollection from '../components/ImportCollection.svelte'
  import Mana from '../components/Mana.svelte'
  import Phrase from '../components/Phrase.svelte'
  import State from '../components/State.svelte'
  import type { PoolCard, PoolPayload } from '../lib/types'

  const P = (k: string) => route.params.get(k) ?? ''
  const q = $derived(P('q'))
  const colors = $derived(P('colors'))
  const kind = $derived(P('kind'))
  const role = $derived(P('role'))
  const format = $derived(P('format'))
  const max = $derived(P('max'))
  const mv = $derived(P('mv'))
  const set = $derived(P('set'))
  const owned = $derived(P('owned'))
  const sort = $derived(P('sort'))
  const offset = $derived(Number(P('offset')) || 0)
  const filtered = $derived(!!(colors || kind || role || format || max || mv || set || owned))

  let data = $state<PoolPayload | null>(null)
  let failed = $state('')
  let busy = $state(false)
  let tries = $state(0)
  let asked = 0

  $effect(() => {
    document.title = 'Cards · Whetstone'
    tries
    const p = new URLSearchParams()
    for (const k of ['q', 'colors', 'kind', 'role', 'format', 'max', 'mv', 'set', 'owned', 'sort', 'offset'])
      if (P(k)) p.set(k, P(k))
    // Only the last question asked may answer: typing sends several, and a
    // short one can come back after the longer one that replaced it.
    const mine = ++asked
    busy = true
    get('/api/cards?' + p).then((d: PoolPayload) => {
      if (mine !== asked) return
      data = d; failed = ''; busy = false
    }).catch(e => {
      if (mine !== asked) return
      failed = String(e.message ?? e); data = null; busy = false
    })
  })

  // ---- the search box. Its own state, so an answer never moves the caret.
  let typed = $state(untrack(() => q))
  let timer: ReturnType<typeof setTimeout>
  $effect(() => { const v = q; untrack(() => { if (v !== typed.trim()) typed = v }) })
  function typing() {
    clearTimeout(timer)
    timer = setTimeout(() => setParams({ q: typed.trim(), offset: null, sort: null }), 300)
  }

  // ---- the sentence
  let open = $state('')
  const opener = (k: string) => ({ get v() { return open === k }, set v(x: boolean) { open = x ? k : open === k ? '' : open } })
  const oColor = opener('color'), oKind = opener('kind'), oRole = opener('role'), oFormat = opener('format'),
        oPrice = opener('price'), oOwned = opener('owned'), oMv = opener('mv'), oSet = opener('set'), 
        // Two steps in one panel: "Choose a set" turns it into the set list.
        oMore = { get v() { return open === 'more' || open === 'pickset' },
                  set v(x: boolean) { open = x ? 'more' : oMore.v ? '' : open } }
  const pick = (patch: Record<string, string | null>, shut = true) => {
    setParams({ ...patch, offset: null }, shut)
    if (shut) open = ''
  }
  function color(k: string) {
    const on = COLORS.map(([c]) => c).filter(c => (c === k) !== colors.includes(c)).join('')
    pick({ colors: on }, false)
  }
  let fmts = $state<Format[]>([])
  $effect(() => { formats().then(f => (fmts = f)).catch(() => {}) })
  const formatName = $derived(fmts.find(f => f.key === format)?.name ?? (format ? format[0].toUpperCase() + format.slice(1) : ''))
  // "Black or green creatures", but "Creatures of any color". Held while the
  // color panel is open, so the phrase doesn't move under the finger using it.
  let colorFirst = $state(untrack(() => !!colors))
  $effect(() => { if (open !== 'color') colorFirst = !!colors })
  const kindWords = $derived(KINDS.find(([k]) => k === kind)?.[1] ?? 'cards')
  const [roleVerb, roleNoun] = $derived(roleWords(role))
  const priceWords = $derived(max ? 'under ' + capWords(Number(max)) : 'at any price')

  let sets = $state<{ code: string; name: string; year: string; cards: number }[]>([])
  let setq = $state('')
  $effect(() => {
    if ((open === 'set' || open === 'pickset' || set) && !sets.length) get('/api/cards/sets').then(d => (sets = d.sets)).catch(() => {})
  })
  const setName = $derived(sets.find(s => s.code === set)?.name ?? set.toUpperCase())
  const setHits = $derived(sets.filter(s => (s.name + ' ' + s.code).toLowerCase().includes(setq.trim().toLowerCase())).slice(0, 40))

  const focus = (el: HTMLElement) => el.focus({ preventScroll: true })
  const tallest = $derived(Math.max(1, ...(data?.prices.counts ?? [1])))
  const clear = () => { setParams({ colors: null, kind: null, role: null, format: null, max: null, mv: null,
                                     set: null, owned: null, offset: null }, true); open = '' }

  // ---- the list
  const KEY = 'whetstone.cards.view'
  let view = $state<'list' | 'pics'>((() => { try { return localStorage.getItem(KEY) === 'pics' ? 'pics' : 'list' } catch { return 'list' } })())
  function show(v: 'list' | 'pics') { view = v; try { localStorage.setItem(KEY, v) } catch { /* private window */ } }

  // Every card on the page in reading order: what the arrow keys, the pinned
  // card and the viewer's next and previous all walk.
  const all = $derived<PoolCard[]>(data ? [...data.names, ...(data.hidden ? [data.hidden] : []), ...data.cards] : [])
  let on = $state('')
  const sel = $derived(all.find(c => c.oracle_id === on) ?? all[0] ?? null)

  const wideQ = window.matchMedia('(min-width: 60rem)')
  let wide = $state(wideQ.matches)
  $effect(() => {
    const f = () => (wide = wideQ.matches)
    wideQ.addEventListener('change', f)
    return () => wideQ.removeEventListener('change', f)
  })
  const pinned = $derived(wide && view === 'list')
  let viewing = $state<number | null>(null)
  let adding = $state<{ oracle_id: string; name: string } | null>(null)
  let importing = $state(false)

  function tap(c: PoolCard) {
    on = c.oracle_id
    if (!pinned) viewing = all.indexOf(c)
  }
  const rowEl = (id: string) => document.getElementById('row-' + id)
  function arrows(e: KeyboardEvent) {
    if (!pinned || (e.key !== 'ArrowDown' && e.key !== 'ArrowUp')) return
    const i = all.findIndex(c => c.oracle_id === (e.target as HTMLElement).id.slice(4))
    const next = all[i + (e.key === 'ArrowDown' ? 1 : -1)]
    if (i < 0 || !next) return
    e.preventDefault()
    on = next.oracle_id
    rowEl(next.oracle_id)?.focus()
  }

  // The pinned card's printings, fetched after the reader settles: arrowing
  // down twenty rows is one request, not twenty.
  const SEEN = new Map<string, any>()
  let body = $state<any | null>(null)
  let wait: ReturnType<typeof setTimeout>
  let epoch = $state(0)
  function fetchCard(id: string) {
    if (SEEN.has(id)) { body = SEEN.get(id); return }
    body = null
    clearTimeout(wait)
    wait = setTimeout(() => get(`/api/card/${id}`).then(b => {
      SEEN.set(id, b)
      if (want === id) body = b
    }).catch(() => {}), 120)
  }
  // A phone answers "what does this card do?" on the spot when the search
  // named one card: the card itself, not a row to tap.
  const lone = $derived(!wide && !!data && data.names.length > 0 && (data.guessed || data.names_total === 1))
  const want = $derived(pinned ? sel?.oracle_id ?? '' : lone ? data!.names[0].oracle_id : '')
  $effect(() => { epoch; if (want) fetchCard(want) })

  function changed(did: boolean) {
    if (!did) return
    SEEN.clear(); epoch++; tries++
  }
  const art = (u: string | null) => u?.replace('/normal/', '/art_crop/') ?? null
  const page = (to: number) => { setParams({ offset: to ? String(to) : null }, true); window.scrollTo({ top: 0 }) }
</script>

{#snippet row(c: PoolCard)}
  <button class="cprow" id="row-{c.oracle_id}" type="button" onclick={() => tap(c)} onkeydown={arrows}
          aria-current={pinned && sel?.oracle_id === c.oracle_id ? 'true' : undefined}>
    {#if art(c.image)}<img class="cpart" src={art(c.image)} alt="" loading="lazy" decoding="async" />
    {:else}<span class="cpart" aria-hidden="true"></span>{/if}
    <span class="cpmain">
      <span class="cpname">{c.name}</span>
      <span class="cpcost"><Mana cost={c.mana_cost} /></span>
      {#if c.blocked}<span class="cpblock">{c.blocked}</span>{/if}
    </span>
    <span class="cpsays">{#each c.says as s}{#if s.hit}<mark>{s.t}</mark>{:else}<Mana cost={s.t} />{/if}{:else}{c.type_line}{/each}</span>
    <span class="cphas">{#if c.own}own {c.own}{:else if c.decks.length}<span class="cpin">in a deck</span>{/if}</span>
    <span class="cpcash">{c.price === null ? '—' : money(c.price)}</span>
  </button>
{/snippet}

{#snippet card(c: PoolCard)}
  {#if c.image}<img class="cpscan" src={c.image} alt="Card scan of {c.name}" width="488" height="680" decoding="async" />
  {:else}<p class="cmnoscan note">No scan on file for this card.</p>{/if}
  <h2 class="cptitle">{c.name}</h2>
  <!-- A ban is said below, for every format that has one. -->
  {#if c.blocked && !c.blocked.startsWith('Banned')}<p class="cpban">Hidden by your filters: {c.blocked[0].toLowerCase() + c.blocked.slice(1)}</p>{/if}
  {#if body?.c?.oracle_id === c.oracle_id}
    <!-- Below the scan, where a screen reader and a small or foreign scan need
         it; the page's own type is easier to read than the card's. -->
    <p class="cprules"><Mana cost={body.c.oracle_text || body.c.type_line} /></p>
    <CardMine mine={body.mine}>{@render add(c)}</CardMine>
  {:else}<p class="cpown">{#if c.own}<b>You own {c.own}</b>{:else}Fetching prices…{/if}</p>{@render add(c)}{/if}
{/snippet}
{#snippet add(c: PoolCard)}
  <button class="btn primary cpadd" type="button" onclick={() => (adding = c)}>Add to a deck</button>
{/snippet}

{#snippet colorPhrase()}<Phrase text={colorFirst ? cap(colorWords(colors)) : colorWords(colors)} label="Color" bind:open={oColor.v}>
      <div class="phcolors">
        {#each COLORS as [k, n] (k)}
          <button type="button" aria-pressed={colors.includes(k)} onclick={() => color(k)}>
            <i class="ms ms-{k}" aria-hidden="true">{k}</i>{n}</button>
        {/each}
      </div>
      <p class="phnote">Cards that need no color outside the ones you pick.</p>
      <div class="phfoot">
        <button class="phlink" type="button" onclick={() => pick({ colors: null })}>All colors</button>
        <button class="btn primary" type="button" onclick={() => (open = '')}>Done</button>
      </div>
    </Phrase>{/snippet}
{#snippet kindPhrase()}<Phrase text={colorFirst ? kindWords : cap(kindWords)} label="Kind of card" bind:open={oKind.v}>
      <div class="phlist">{#each KINDS as [k, n] (k)}<button type="button" aria-pressed={kind === k}
        onclick={() => pick({ kind: k })}>{n}</button>{/each}</div>
    </Phrase>{/snippet}

<header class="cphead">
  <h1 class="vh">Cards</h1>
  <form role="search" onsubmit={e => { e.preventDefault(); clearTimeout(timer); setParams({ q: typed.trim(), offset: null, sort: null }, true) }}>
    <input class="cpsearch" type="search" bind:value={typed} oninput={typing} maxlength="200"
           aria-label="Search cards" placeholder="A card's name, or what it does" autocomplete="off"
           autocapitalize="off" spellcheck="false" enterkeyhint="search" />
  </form>

  <p class="cpline">
    {#if colorFirst}{@render colorPhrase()}{' '}{@render kindPhrase()}
    {:else}{@render kindPhrase()} of {@render colorPhrase()}{/if}
    {roleVerb}
    <Phrase text={roleNoun} label="What it does" bind:open={oRole.v}>
      <div class="phlist two"><button type="button" aria-pressed={!role} onclick={() => pick({ role: null })}>anything</button>
        {#each ROLES as r (r)}<button type="button" aria-pressed={role === r}
          onclick={() => pick({ role: r })}>{roleName(r)}</button>{/each}</div>
    </Phrase>, legal in
    <Phrase text={formatName || 'any format'} label="Format" bind:open={oFormat.v}>
      <div class="phlist"><button type="button" aria-pressed={!format} onclick={() => pick({ format: null })}>any format</button>
        {#each fmts as f (f.key)}<button type="button" aria-pressed={format === f.key}
          onclick={() => pick({ format: f.key })}>{f.name}</button>{/each}</div>
    </Phrase>,
    <Phrase text={priceWords} label="Price" bind:open={oPrice.v} wide>
      <p class="phnote top">What these cards cost. Pick the most you'd pay.</p>
      {#if data}
        <div class="phbars">
          {#each data.prices.counts as n, i (i)}
            {@const top = data.prices.caps[i]}
            {@const kept = !max || (top !== undefined && top <= Number(max))}
            <button type="button" class:kept aria-pressed={top === undefined ? !max : Number(max) === top}
                    aria-label={top === undefined ? `Any price: ${n} cards cost more than ${capWords(data.prices.caps.at(-1)!)}`
                      : `Under ${capWords(top)}: ${n} cards in this step`}
                    onclick={() => pick({ max: top === undefined ? null : String(top) }, false)}>
              <span class="n">{n >= 10000 ? Math.round(n / 1000) + 'k' : n.toLocaleString()}</span>
              <span class="phbar" style="height:{Math.max(3, Math.round(n / tallest * 96))}px"></span>
              <span class="c">{top === undefined ? 'any' : capWords(top)}</span>
            </button>
          {/each}
        </div>
      {/if}
      <div class="phfoot">
        <span class="phnote">{#if data?.prices.unpriced}{data.prices.unpriced.toLocaleString()} more have no price{/if}</span>
        <button class="btn primary" type="button" onclick={() => (open = '')}>Done</button>
      </div>
    </Phrase>{#if mv}, costing
      <Phrase text="{mv} mana or less" label="Mana value" bind:open={oMv.v}>{@render mvs()}</Phrase>{/if}{#if set},
      from <Phrase text={setName} label="Set" bind:open={oSet.v}>{@render setpick()}</Phrase>{/if},
    <Phrase text={OWNED.find(([k]) => k === owned)?.[1] ?? 'owned or not'} label="Owned" bind:open={oOwned.v}>
      <div class="phlist">{#each OWNED as [k, n] (k)}<button type="button" aria-pressed={owned === k}
        onclick={() => pick({ owned: k })}>{n}</button>{/each}</div>
    </Phrase>{#if !mv || !set}{' '}<span class="cpmorewrap"><Phrase text="and…" label="Add a filter" bind:open={oMore.v}>
      {#if open === 'pickset'}{@render setpick()}{:else}{#if !mv}<p class="phhead">Mana value</p>{@render mvs()}{/if}
      {#if !set}<p class="phhead">Set</p>
        <button class="phlink" type="button" onclick={() => { open = 'pickset' }}>Choose a set</button>{/if}{/if}
    </Phrase></span>{/if}
  </p>
</header>

{#snippet mvs()}
  <div class="phmv">{#each [0, 1, 2, 3, 4, 5, 6, 7] as n (n)}<button type="button" aria-pressed={mv === String(n)}
    onclick={() => pick({ mv: String(n) })}>{n}</button>{/each}</div>
  {#if mv}<button class="phlink" type="button" onclick={() => pick({ mv: null })}>Any mana value</button>
  {:else}<p class="phnote">That much mana or less.</p>{/if}
{/snippet}
{#snippet setpick()}
  <input class="phfind" type="search" bind:value={setq} use:focus placeholder="Set name" aria-label="Find a set" />
  <div class="phlist tall">
    {#if set}<button type="button" onclick={() => pick({ set: null })}>any set</button>{/if}
    {#each setHits as s (s.code)}<button type="button" aria-pressed={set === s.code}
      onclick={() => pick({ set: s.code })}>{s.name} <span class="cpyear">{s.year}</span></button>{:else}
      <p class="phnote">{sets.length ? 'No set by that name.' : 'Fetching sets…'}</p>{/each}
  </div>
{/snippet}

{#if failed}
  <State kind="failed" text="Couldn't fetch the cards." action={{ label: 'Try again', onclick: () => tries++ }}>
    <p>{failed}</p></State>
{:else if !data}
  <State kind="loading" text="Laying out the cards…" />
{:else}
  <div class="cpbar" aria-live="polite" aria-busy={busy}>
    {#if data.total || !data.names.length}
    <span><b class="cpn">{data.total.toLocaleString()}</b> {data.total === 1 ? 'card' : 'cards'}{q && data.names.length ? ' by what they do' : ''}</span>
    {:else}<span>{data.guessed ? 'No card has exactly that name' : 'Found by name'}</span>{/if}
    {#if data.collection && data.total}<span class="cphave" class:none={!data.owned}>{data.owned.toLocaleString()} owned</span>{/if}
    <button class="cpimport" type="button" onclick={() => (importing = true)}>{data.collection
      ? 'Update your collection' : 'Import your collection'}</button>
    <span class="sp"></span>
    {#if data.total > 1}<label class="cpsort">Sort by <select value={data.sort} onchange={e => pick({ sort: e.currentTarget.value }, false)}>
      {#if q}<option value="match">best match</option>{/if}
      {#each SORTS as [k, n] (k)}<option value={k}>{n}</option>{/each}</select></label>{/if}
    {#if data.total}<span class="cpviews" role="group" aria-label="Show as">
      <button type="button" aria-pressed={view === 'list'} onclick={() => show('list')}>List</button>
      <button type="button" aria-pressed={view === 'pics'} onclick={() => show('pics')}>Pictures</button></span>{/if}
  </div>

  <div class="cpbody" class:pinned>
    <div class="cplist">
      {#if data.names.length}
        <section>
          <h2 class="cpsec">{data.guessed ? 'Closest name' : data.names_total === 1 ? 'The card with that name' : 'Cards with that name'}</h2>
          {#if lone}
            <div class="cplone">{@render card(data.names[0])}</div>
            {#each data.names.slice(1) as c (c.oracle_id)}{@render row(c)}{/each}
          {:else}{#each data.names as c (c.oracle_id)}{@render row(c)}{/each}{/if}
          {#if data.names_total > data.names.length}<p class="note">And {(data.names_total - data.names.length).toLocaleString()} more. Add another word of the name to narrow it.</p>{/if}
        </section>
      {/if}
      {#if data.hidden}
        <section><h2 class="cpsec">Hidden by your filters</h2>{@render row(data.hidden)}</section>
      {/if}
      {#if data.cards.length}
        <section>
          {#if q}<h2 class="cpsec">Cards that do that</h2>{/if}
          {#if view === 'pics'}
            <div class="cppics">
              {#each data.cards as c (c.oracle_id)}
                <button class="cppic" type="button" onclick={() => tap(c)} aria-label="{c.name}{c.own ? `, own ${c.own}` : ''}">
                  <!-- The name is there for a picture that fails, too: app.css
                       shows it when the image is `.noimg` (lib/images.ts). -->
                  {#if c.image}<img src={c.image} alt="" loading="lazy" decoding="async" width="488" height="680" />{/if}
                  <span class="cpnopic">{c.name}</span>
                  <span class="cpunder"><span class="cphave">{c.own ? `own ${c.own}` : ''}</span><span
                    class="cpcash">{c.price === null ? '—' : money(c.price)}</span></span>
                </button>
              {/each}
            </div>
          {:else}{#each data.cards as c (c.oracle_id)}{@render row(c)}{/each}{/if}
        </section>
        {#if data.total > data.limit}
          <div class="runs cprun">
            {#if offset > 0}<button class="btn" type="button" onclick={() => page(Math.max(0, offset - data!.limit))}>Previous</button>{/if}
            <span class="tlabel">{(offset + 1).toLocaleString()}–{Math.min(offset + data.limit, data.total).toLocaleString()} of {data.total.toLocaleString()}</span>
            {#if offset + data.limit < data.total}<button class="btn" type="button" onclick={() => page(offset + data!.limit)}>Next</button>{/if}
          </div>
        {/if}
      {:else if owned === 'mine' && !data.collection}
        <State kind="empty" text="Whetstone doesn't know what you own yet."
               action={{ label: 'Import your collection', onclick: () => (importing = true) }} />
      {:else if !data.names.length && !data.hidden}
        <State kind="empty" text={q ? 'No card matches that.' : 'No card fits all of that.'}
               action={filtered ? { label: 'Clear the filters', onclick: clear } : undefined} />
      {/if}
      {#if data.weak && q}
        <!-- Where an inference step would go, if a search ever NEEDS one (D6). -->
        <div class="cpweak"><p class="t">Not the card you meant?</p>
          <p>Try words that would be printed on the card, or add its color or cost, like “white, two mana”.</p></div>
      {/if}
      <p class="note cpsrc">Most played is by EDHREC's Commander ranking. <a href="/corpus" use:link>Where the
        roles and prices come from</a></p>
    </div>
    {#if pinned && sel}
      <aside class="cppin" aria-label="Selected card">{@render card(sel)}</aside>
    {/if}
  </div>
{/if}

{#if viewing !== null && all[viewing]}
  <CardModal cards={all} index={viewing} group="card" rolesLabel="What it does"
             onIndex={i => (viewing = i)} onAdd={c => { viewing = null; adding = c }}
             onClose={c => { viewing = null; rowEl(c.oracle_id)?.focus() }} />
{/if}
{#if adding}<AddToDeck card={adding} onClose={did => { adding = null; changed(did) }} />{/if}
{#if importing}<ImportCollection onClose={did => { importing = false; changed(did) }} />{/if}
