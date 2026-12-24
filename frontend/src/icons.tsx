/** Набор значков 24×24 одной толщины. Значок всегда стоит рядом с подписью или повторён в aria-label. */
const PATHS = {
  search: 'M10.5 17a6.5 6.5 0 1 0 0-13 6.5 6.5 0 0 0 0 13zM15.5 15.5 20.5 20.5',
  box: 'M4 8.2 12 4l8 4.2v8L12 20.4 4 16.2zM4 8.2l8 4.2 8-4.2M12 12.4v8M8 6.1l8 4.2',
  plan: 'M4 4h16v16H4zM4 10h7V4M11 13v7M15 13h5',
  clock: 'M12 20.5a8.5 8.5 0 1 0 0-17 8.5 8.5 0 0 0 0 17zM12 7.5V12l3.2 2.2',
  chart: 'M5 20v-7M12 20V5M19 20v-10M3 20.5h18',
  gear: 'M4 7h9M17 7h3M4 17h3M11 17h9M15 9.2a2.2 2.2 0 1 0 0-4.4 2.2 2.2 0 0 0 0 4.4zM9 19.2a2.2 2.2 0 1 0 0-4.4 2.2 2.2 0 0 0 0 4.4z',
  more: 'M5 12h.01M12 12h.01M19 12h.01',
  camera: 'M4 8h3.5L9 5.5h6L16.5 8H20v11H4zM12 16.5a3.2 3.2 0 1 0 0-6.4 3.2 3.2 0 0 0 0 6.4z',
  list: 'M9 6h11M9 12h11M9 18h11M4 6l1 1 1.6-2M4 12l1 1 1.6-2M4 18l1 1 1.6-2',
  back: 'M19 12H5M11 6l-6 6 6 6',
  close: 'M6 6l12 12M18 6 6 18',
  plus: 'M12 5v14M5 12h14',
  check: 'M5 12.5 10 17.5 19.5 7',
  straight: 'M12 20V5M6.5 10.5 12 5l5.5 5.5',
  left: 'M18 20v-9H6M10.5 6 5.5 11l5 5',
  right: 'M6 20v-9h12M13.5 6l5 5-5 5',
  turn: 'M8 20V9a4 4 0 0 1 8 0v7M12.5 13 16 16.5 19.5 13',
  shelf: 'M4 4v16M20 4v16M4 9h16M4 15h16M8 9V6h4v3M12 15v-3h4v3',
  stairs: 'M4 19h4v-4h4v-4h4V7h4',
  pin: 'M12 21s-6.5-6-6.5-11a6.5 6.5 0 0 1 13 0c0 5-6.5 11-6.5 11zM12 12.3a2.3 2.3 0 1 0 0-4.6 2.3 2.3 0 0 0 0 4.6z',
  sun: 'M12 16.5a4.5 4.5 0 1 0 0-9 4.5 4.5 0 0 0 0 9zM12 2.5v2M12 19.5v2M2.5 12h2M19.5 12h2M5.3 5.3l1.4 1.4M17.3 17.3l1.4 1.4M18.7 5.3l-1.4 1.4M6.7 17.3l-1.4 1.4',
  moon: 'M19.5 14.5A8 8 0 0 1 9.5 4.5a8 8 0 1 0 10 10z',
  screen: 'M3 5h18v11H3zM9 20h6M12 16v4',
  sound: 'M4 9.5v5h3.5L12 18.5v-13L7.5 9.5zM15.5 9a4 4 0 0 1 0 6M18 6.5a7.5 7.5 0 0 1 0 11',
  phone: 'M8 2.500h8a2 2 0 0 1 2 2v15a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2v-15a2 2 0 0 1 2-2zM10.5 18.500h3',
  print: 'M7 9V4h10v5M7 17H4V9h16v8h-3M7 14h10v6H7z',
  edit: 'M4 20l1-4L16.5 4.5l3 3L8 19zM14 7l3 3',
  file: 'M6 3.5h8l4 4v13H6zM14 3.5v4h4',
  down: 'M12 4v11M7 10.5l5 5 5-5M5 20h14',
  up: 'M12 16V5M7 9.5l5-5 5 5M5 20h14',
  undo: 'M8.5 5 4 9.5 8.5 14M4 9.5h10a5.5 5.5 0 0 1 0 11h-3',
  redo: 'M15.5 5 20 9.5 15.5 14M20 9.5H10a5.5 5.5 0 0 0 0 11h3',
  cursor: 'M5 4l6.5 15.5 2.3-6.2 6.2-2.3z',
  zone: 'M5 5h14v14H5zM5 5h.01M19 5h.01M19 19h.01M5 19h.01',
  wall: 'M3 19 9 6l12 4',
  obstacle: 'M5 5h14v14H5zM5 12l7-7M5 19 19 5M12 19l7-7',
  rack: 'M3 8h18v8H3zM9 8v8M15 8v8M3 19h18',
  node: 'M12 15.5a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7zM12 3v5.5M12 15.5V21',
  access: 'M12 5l7 7-7 7-7-7z',
  path: 'M6 8a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5zM18 21a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5zM6 8v3.5h12V16',
  ruler: 'M3 9h18v6.5H3zM7 9v3M11 9v3M15 9v3M19 9v2',
  spark: 'M12 3.5l1.9 6.6 6.6 1.9-6.6 1.9-1.9 6.6-1.9-6.6L3.5 12l6.6-1.9z',
  alert: 'M12 4 21 19.5H3zM12 10v4.5M12 17v.01',
  home: 'M4 11 12 4.5 20 11v9H4zM10 20v-5.5h4V20',
} as const
export type IconName = keyof typeof PATHS

export function Icon({ name, size = 22 }: { name: IconName; size?: number }) {
  return (
    <svg className="icon" width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={name === 'more' ? 3 : 1.9} strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d={PATHS[name]} />
    </svg>
  )
}
