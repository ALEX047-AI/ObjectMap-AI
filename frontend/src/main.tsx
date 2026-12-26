import '@fontsource/ibm-plex-mono/cyrillic-400.css'
import '@fontsource/ibm-plex-mono/latin-400.css'
import '@fontsource-variable/golos-text/index.css'
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { App } from './App'
import { SITE } from './lib/engine'
import { Boot } from './site/Boot'
import './styles.css'

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    {SITE ? <Boot><App /></Boot> : <App />}
  </StrictMode>,
)
