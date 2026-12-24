import { Icon } from '../icons'
import { useMedia } from '../lib/api'

/** Маленькая картинка предмета. Без фотографии остаётся значок, а не пустое место. */
export function Tile({ id, big }: { id: string | null | undefined; big?: boolean }) {
  const url = useMedia(id)
  const className = `tile${big ? ' big' : ''}`
  return url ? <img className={className} src={url} alt="" /> : <span className={className}><Icon name="box" size={big ? 34 : 24} /></span>
}
