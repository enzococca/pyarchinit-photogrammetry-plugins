// La slide di testo: titolo e poche righe, grandi. La stessa in scena e nel costruttore
import { crea } from './archivio.js'
export const lavagna = s => crea('div', { className: 'lavagna' }, crea('h2', { textContent: s.titolo || '' }), crea('ul', {}, ...(s.righe ?? []).map(r => crea('li', { textContent: r }))))
