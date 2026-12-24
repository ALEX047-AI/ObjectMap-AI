import { createContext, useContext } from 'react'
import type { Floor, MapDocument, Profile, Space } from './lib/types'

export type Screen = 'navigator' | 'studio' | 'catalog' | 'memory' | 'analytics' | 'settings'

export interface AppState {
  space: Space
  floor: Floor
  profile: Profile
  /** Действующая карта этажа; null — этаж ещё не опубликован. */
  map: MapDocument | null
  can: { operate: boolean; edit: boolean }
  /** Перечитать пространство и карту после изменения на сервере. */
  refresh: () => void
  go: (screen: Screen, params?: Record<string, string>) => void
  /** Открыть другой этаж, не теряя остального адреса: найденный предмет и старт остаются. */
  showFloor: (id: string, extra?: Record<string, string>) => void
  params: URLSearchParams
  notify: (text: string) => void
}

export const AppContext = createContext<AppState | null>(null)
export function useApp(): AppState {
  const value = useContext(AppContext)
  if (!value) throw new Error('AppContext не задан')
  return value
}
