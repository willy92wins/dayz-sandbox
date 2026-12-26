// Idioma de la web. El texto en español es la clave y va en el código; el inglés, en en.ts.
// Se elige una vez al cargar (lo guardado, o el idioma del navegador): cambiarlo recarga la página.
import { EN, EN_BACKEND } from './en';

export type Lang = 'es' | 'en';
export const LANGS: ReadonlyArray<readonly [Lang, string]> = [['en', 'English'], ['es', 'Español']];
const STORAGE_KEY = 'dsbx_lang';

function pickLang(): Lang {
  try {
    const saved = localStorage.getItem(STORAGE_KEY);
    if (saved === 'es' || saved === 'en') return saved;
  } catch {
    // Sin localStorage manda el navegador.
  }
  return /^es\b/i.test(navigator.language) ? 'es' : 'en';
}

export const LANG: Lang = pickLang();
document.documentElement.lang = LANG;

export function setLang(lang: Lang): void {
  localStorage.setItem(STORAGE_KEY, lang);
  location.reload();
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

const holes = (template: string): number => template.split('{').length;

/** Mensaje que manda el backend, siempre en español. Si no se reconoce, se enseña tal cual. */
export function trMsg(msg: string): string {
  if (LANG === 'es') return msg;
  patterns ??= Object.entries(EN_BACKEND)
    // Primero las concretas: «No existe esa clave» antes que «No existe {0}».
    .sort(([a], [b]) => holes(a) - holes(b) || b.length - a.length)
    .map(([es, en]) => [
      new RegExp('^' + es.replace(/[.*+?^$()|[\]\\]/g, '\\$&').replace(/\{\d\}/g, '([\\s\\S]*?)') + '$'),
      en,
    ]);
  for (const [re, en] of patterns) {
    const m = re.exec(msg);
    if (m) return fill(en, m.slice(1).map(words));
  }
  return msg;
}
