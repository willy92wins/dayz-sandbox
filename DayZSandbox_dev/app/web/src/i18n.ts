// Idioma de la web. El texto en español es la clave y va en el código; el inglés, en en.ts.
// Se elige una vez al cargar: dsbx_lang en la URL (elección explícita), lo guardado o el navegador.
// Cambiarlo recarga la página; si localStorage no se puede usar, la elección vive en la URL.
import { EN, EN_BACKEND } from './en';

export type Lang = 'es' | 'en';
export const LANGS: ReadonlyArray<readonly [Lang, string]> = [['en', 'English'], ['es', 'Español']];
const STORAGE_KEY = 'dsbx_lang';

function readStoredLang(): Lang | null {
  try {
    const saved = localStorage.getItem(STORAGE_KEY);
    if (saved === 'es' || saved === 'en') return saved;
  } catch {
    // Sin lectura: no hay valor guardado utilizable.
  }
  return null;
}

function readUrlLang(): Lang | null {
  try {
    const value = new URL(location.href).searchParams.get(STORAGE_KEY);
    if (value === 'es' || value === 'en') return value;
  } catch {
    // Sin URL legible: no hay override.
  }
  return null;
}

// Deja la URL con dsbx_lang=lang, o lo quita si lang es null. No toca ruta, otros parámetros ni hash.
// Devuelve true si ya se ha navegado con location.replace; false si no se ha navegado.
function setUrlLang(lang: Lang | null): boolean {
  let url: URL;
  try {
    url = new URL(location.href);
  } catch {
    return false;
  }

  const rawQuery = url.search.startsWith('?') ? url.search.slice(1) : url.search;
  const segments = rawQuery === '' ? [] : rawQuery.split('&');
  const kept: string[] = [];
  let langCount = 0;
  let singleValue: string | null = null;

  for (const segment of segments) {
    const params = new URLSearchParams('?' + segment);
    const firstKey = params.keys().next();
    if (!firstKey.done && firstKey.value === STORAGE_KEY) {
      langCount++;
      singleValue = params.get(STORAGE_KEY);
    } else {
      kept.push(segment);
    }
  }

  if (lang === null) {
    if (langCount === 0) return false;
  } else {
    // Ya hay una unica clave con el valor pedido: no se reordena ni se recodifica la URL.
    if (langCount === 1 && singleValue === lang) return false;
    kept.push(STORAGE_KEY + '=' + lang);
  }

  const nextQuery = kept.join('&');
  if (nextQuery === rawQuery) return false;
  url.search = nextQuery === '' ? '' : '?' + nextQuery;

  const next = url.toString();
  try {
    history.replaceState(history.state, '', next);
    return false;
  } catch {
    // Si no se puede editar el historial, navega una sola vez conservando la URL elegida.
    location.replace(next);
    return true;
  }
}

function pickLang(): Lang {
  const saved = readStoredLang();
  const fromUrl = readUrlLang();
  if (fromUrl) return fromUrl;
  if (saved) return saved;
  return /^es\b/i.test(navigator.language) ? 'es' : 'en';
}

export const LANG: Lang = pickLang();
document.documentElement.lang = LANG;

export function setLang(lang: Lang): void {
  if (lang !== 'es' && lang !== 'en') return;

  let wrote = false;
  try {
    localStorage.setItem(STORAGE_KEY, lang);
    // Comprobar de verdad que se puede leer lo escrito: el permiso de lectura puede faltar
    // aunque setItem funcione, y no podemos confiar en el estado de la carga inicial.
    wrote = localStorage.getItem(STORAGE_KEY) === lang;
  } catch {
    // Sin escritura/lectura: la elección se guarda en la URL.
  }

  // Prioridad: URL válida > localStorage > navegador.
  // Si localStorage sirve (escritura y lectura comprobadas), se quita el override de la URL
  // para que no quede viejo y la próxima elección normal mande. Si no sirve, se actualiza la URL.
  const navigated = setUrlLang(wrote ? null : lang);
  if (!navigated) location.reload();
}

function fill(text: string, args: readonly unknown[]): string {
  return text.replace(/\{(\d)\}/g, (_, i) => String(args[Number(i)]));
}

/** Texto de la interfaz. `{0}`, `{1}`… son los argumentos. */
export function tr(es: string, ...args: unknown[]): string {
  return fill(LANG === 'en' ? EN[es] ?? es : es, args);
}

/** Número con un decimal, con la coma o el punto del idioma. */
export function decimal(text: string): string {
  return LANG === 'en' ? text : text.replace('.', ',');
}

// Lo que rellena un hueco puede ser una lista de palabras nuestras: «act-01: vestuario, act-02: marca».
const words = (arg: string): string => arg.split(/([,;:·] )/).map((w) => EN[w] ?? w).join('');

let patterns: Array<[RegExp, string]> | null = null;
let ordinaryPatterns: Array<[RegExp, string]> | null = null;

const holes = (template: string): number => template.split('{').length;

function buildPatterns(includeLiterals: boolean): Array<[RegExp, string]> {
  return Object.entries(EN_BACKEND)
    // Primero las concretas: «No existe esa clave» antes que «No existe {0}».
    .sort(([a], [b]) => holes(a) - holes(b) || b.length - a.length)
    .filter(([es]) => includeLiterals || es.includes('{') || es.includes('}'))
    .map(([es, en]): [RegExp, string] => [
      new RegExp('^' + es.replace(/[.*+?^$()|[\]\\]/g, '\\$&').replace(/\{\d\}/g, '([\\s\\S]*?)') + '$'),
      en,
    ]);
}

function endsWithLineTerminator(msg: string): boolean {
  const code = msg.charCodeAt(msg.length - 1);
  return code === 0x0a || code === 0x0d || code === 0x2028 || code === 0x2029;
}

/** Mensaje que manda el backend, siempre en español. Si no se reconoce, se enseña tal cual. */
export function trMsg(msg: string): string {
  if (LANG === 'es') return msg;
  if (!msg.includes('{') && !msg.includes('}') && Object.prototype.hasOwnProperty.call(EN_BACKEND, msg)) {
    const en = EN_BACKEND[msg]!;
    return en.includes('{') ? fill(en, []) : en;
  }
  // Las claves sin llaves ya se han resuelto por coincidencia exacta o no pueden coincidir
  // salvo antes de un terminador final. Para ese caso se conserva la lista completa original.
  const list = endsWithLineTerminator(msg)
    ? (patterns ??= buildPatterns(true))
    : (ordinaryPatterns ??= buildPatterns(false));
  for (const [re, en] of list) {
    const m = re.exec(msg);
    if (m) return fill(en, m.slice(1).map(words));
  }
  return msg;
}
