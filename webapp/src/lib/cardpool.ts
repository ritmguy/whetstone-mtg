// The Cards page's sentence: each filter as the words it reads as.
// "Black or green creatures that do recursion, legal in Commander, under $5,
// owned or not" (plans/card-pool.md D8).

import { roleName } from './roles'
import { market } from './money.svelte'

export const COLORS: [string, string][] = [
  ['W', 'white'], ['U', 'blue'], ['B', 'black'], ['R', 'red'], ['G', 'green'], ['C', 'colorless']]

export const KINDS: [string, string][] = [
  ['', 'cards'], ['creature', 'creatures'], ['instant', 'instants'], ['sorcery', 'sorceries'],
  ['artifact', 'artifacts'], ['enchantment', 'enchantments'], ['planeswalker', 'planeswalkers'],
  ['land', 'lands'], ['battle', 'battles'], ['commander', 'commanders']]

export const OWNED: [string, string][] = [
  ['', 'owned or not'], ['mine', 'that I own'], ['not', "that I don't own"]]

export const SORTS: [string, string][] = [
  ['played', 'most played'], ['price', 'price, low to high'], ['price_desc', 'price, high to low'],
  ['mv', 'mana value'], ['name', 'name']]

export const ROLES = ['ramp', 'fixing', 'card_advantage', 'tutor', 'recursion', 'removal_spot',
  'removal_flexible', 'removal_mass', 'counterspell', 'protection', 'token_maker', 'anthem',
  'sac_outlet', 'evasion_grant', 'graveyard_hate', 'lifegain', 'theft', 'neutralise', 'stax']

export const cap = (s: string) => s[0].toUpperCase() + s.slice(1)

export function colorWords(colors: string): string {
  const on = COLORS.filter(([k]) => colors.includes(k)).map(([, n]) => n)
  if (!on.length) return 'any color'
  return on.length === 1 ? on[0] : on.slice(0, -1).join(', ') + ' or ' + on.at(-1)
}

/** A role's name is a count noun ("board wipes"), a mass noun ("ramp") or a
 *  verb ("gives evasion"), and each takes its own words in front. */
const COUNTED = new Set(['tutor', 'removal_mass', 'counterspell', 'token_maker', 'anthem', 'sac_outlet'])
export function roleWords(role: string): [string, string] {
  if (!role) return ['that do', 'anything']
  if (role === 'evasion_grant') return ['that', 'give evasion']
  return [COUNTED.has(role) ? 'that are' : 'that do', roleName(role)]
}

/** 0.25 -> "25¢"; a euro member reads "€0.25", since a bare ¢ is a dollar's. */
export function capWords(v: number): string {
  const m = market()
  if (v < 1) return m.market === 'usd' ? `${Math.round(v * 100)}¢` : m.symbol + v.toFixed(2)
  return m.symbol + (Number.isInteger(v) ? v : v.toFixed(2))
}
