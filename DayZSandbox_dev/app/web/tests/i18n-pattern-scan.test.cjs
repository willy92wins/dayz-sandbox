'use strict';

const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

function findSource() {
  const here = __dirname;
  const cwd = process.cwd();
  const candidates = [
    process.env.DSBX_I18N_TS,
    process.env.I18N_TS,
    path.join(here, 'i18n.ts'),
    path.join(here, 'src', 'i18n.ts'),
    path.join(here, '..', 'src', 'i18n.ts'),
    path.join(here, '..', 'i18n.ts'),
    path.join(cwd, 'app', 'web', 'src', 'i18n.ts'),
    path.join(cwd, 'src', 'i18n.ts'),
    path.join(cwd, 'web', 'src', 'i18n.ts'),
    path.join(cwd, 'app', 'web', 'i18n.ts'),
  ];
  for (const candidate of candidates) {
    if (candidate && fs.existsSync(candidate) && fs.statSync(candidate).isFile()) {
      return path.resolve(candidate);
    }
  }
  throw new Error('Cannot find i18n.ts; set DSBX_I18N_TS.');
}

function loadTypeScript(nearDir) {
  const searchPaths = [__dirname, nearDir, path.resolve(nearDir, '..'), process.cwd()];
  for (const base of searchPaths) {
    try {
      return require(require.resolve('typescript', { paths: [base] }));
    } catch (err) {
      // Try the next installed location.
    }
  }
  throw new Error('Cannot resolve typescript; install app/web dependencies first.');
}

const i18nPath = findSource();
const enPath = path.join(path.dirname(i18nPath), 'en.ts');
assert.ok(fs.existsSync(enPath) && fs.statSync(enPath).isFile(), 'en.ts must be next to i18n.ts');
const ts = loadTypeScript(path.dirname(i18nPath));

function createRealm(lang) {
  const execState = { count: 0 };
  const storage = new Map();
  const navigation = { reloads: 0, replaced: [], replaceStates: 0 };
  const localLocation = {
    href: 'https://sandbox.invalid/app/?dsbx_lang=' + lang,
    reload() {
      navigation.reloads += 1;
    },
    replace(next) {
      navigation.replaced.push(String(next));
      this.href = String(next);
    },
  };
  const context = {
    console,
    URL,
    URLSearchParams,
    location: localLocation,
    history: {
      state: null,
      replaceState(state, title, url) {
        this.state = state;
        navigation.replaceStates += 1;
        try {
          localLocation.href = new URL(String(url), localLocation.href).href;
        } catch (err) {
          // Leave the URL untouched for the test.
        }
      },
    },
    localStorage: {
      getItem(key) {
        return storage.has(String(key)) ? storage.get(String(key)) : null;
      },
      setItem(key, value) {
        storage.set(String(key), String(value));
      },
      removeItem(key) {
        storage.delete(String(key));
      },
      clear() {
        storage.clear();
      },
    },
    navigator: { language: 'es-ES' },
    document: { documentElement: { lang: '' } },
  };
  vm.createContext(context);
  context.__execState = execState;
  const instrumentSource = [
    '(function () {',
    '  var originalExec = RegExp.prototype.exec;',
    '  RegExp.prototype.exec = function (value) {',
    '    __execState.count += 1;',
    '    return originalExec.call(this, value);',
    '  };',
    '})();',
  ].join('\n');
  vm.runInContext(instrumentSource, context, { filename: 'instrument-regexp.js' });
  return { context, execState, navigation };
}

function createTsLoader(context) {
  const cache = new Map();

  function resolveFile(spec, from) {
    if (!spec.startsWith('.') && !path.isAbsolute(spec)) {
      throw new Error('Unsupported import in i18n test: ' + spec);
    }
    const base = path.resolve(path.dirname(from), spec);
    const candidates = [base, base + '.ts', base + '.tsx', base + '.js', path.join(base, 'index.ts')];
    for (const candidate of candidates) {
      if (fs.existsSync(candidate) && fs.statSync(candidate).isFile()) return candidate;
    }
    throw new Error('Cannot resolve import ' + spec + ' from ' + from);
  }

  function load(file) {
    const absolute = path.resolve(file);
    if (cache.has(absolute)) return cache.get(absolute).exports;
    const source = fs.readFileSync(absolute, 'utf8');
    const output = ts.transpileModule(source, {
      compilerOptions: {
        module: ts.ModuleKind.CommonJS,
        target: ts.ScriptTarget.ES2020,
      },
      fileName: absolute,
    }).outputText;
    const module = { exports: {} };
    cache.set(absolute, module);
    const wrapperSource = '(function (exports, require, module, __filename, __dirname) {\n' + output + '\n})';
    const wrapper = vm.runInContext(wrapperSource, context, { filename: absolute });
    const localRequire = function (spec) {
      return load(resolveFile(spec, absolute));
    };
    wrapper(module.exports, localRequire, module, absolute, path.dirname(absolute));
    return module.exports;
  }

  return load;
}

function makeReference(EN, EN_BACKEND) {
  const holes = function (template) {
    return template.split('{').length;
  };
  const fill = function (text, args) {
    return text.replace(/\{(\d)\}/g, function (_, index) {
      return String(args[Number(index)]);
    });
  };
  const words = function (arg) {
    return arg
      .split(/([,;:·] )/)
      .map(function (word) {
        return EN[word] ?? word;
      })
      .join('');
  };
  const patterns = Object.entries(EN_BACKEND)
    .sort(function (a, b) {
      return holes(a[0]) - holes(b[0]) || b[0].length - a[0].length;
    })
    .map(function (entry) {
      const es = entry[0];
      const en = entry[1];
      const source = es.replace(/[.*+?^$()|[\]\\]/g, '\\$&').replace(/\{\d\}/g, '([\\s\\S]*?)');
      return [new RegExp('^' + source + '$'), en];
    });
  const trMsg = function (msg) {
    if (!msg.includes('{') && !msg.includes('}') && Object.prototype.hasOwnProperty.call(EN_BACKEND, msg)) {
      const en = EN_BACKEND[msg];
      return en.includes('{') ? fill(en, []) : en;
    }
    for (const pair of patterns) {
      const match = pair[0].exec(msg);
      if (match) return fill(pair[1], match.slice(1).map(words));
    }
    return msg;
  };
  return { trMsg, fill, words };
}

function instantiate(template, values) {
  let index = 0;
  return template.replace(/\{\d\}/g, function () {
    const value = values[index % values.length];
    index += 1;
    return value;
  });
}

(function main() {
  const enRealm = createRealm('en');
  const loadEnRealm = createTsLoader(enRealm.context);
  const enModule = loadEnRealm(enPath);
  const i18n = loadEnRealm(i18nPath);
  assert.equal(i18n.LANG, 'en');
  assert.equal(typeof i18n.trMsg, 'function');

  const EN = enModule.EN;
  const EN_BACKEND = enModule.EN_BACKEND;
  assert.ok(EN && typeof EN === 'object' && !Array.isArray(EN));
  assert.ok(EN_BACKEND && typeof EN_BACKEND === 'object' && !Array.isArray(EN_BACKEND));
  const keys = Object.keys(EN_BACKEND);
  assert.ok(keys.length > 0, 'genuine EN_BACKEND must not be empty');
  assert.ok(Object.keys(EN).length > 0, 'genuine EN must not be empty');

  const literalKeys = keys.filter(function (key) {
    return !key.includes('{') && !key.includes('}');
  });
  const bracedKeys = keys.filter(function (key) {
    return key.includes('{') || key.includes('}');
  });
  assert.ok(literalKeys.length > 0, 'there must be no-brace literal keys');
  assert.ok(bracedKeys.length > 0, 'there must be braced/template keys');
  assert.equal(literalKeys.length + bracedKeys.length, keys.length);

  const reference = makeReference(EN, EN_BACKEND);
  const suffixes = ['', '\n', '\r', '\r\n', '\u2028', '\u2029', '\n\n', '\r\n\n', '\r\r', ' z', '\nz'];

  // Every dictionary key, including the unusual regex-brace key, across ordinary
  // and trailing line-terminator suffixes must match the full legacy algorithm.
  for (const key of keys) {
    for (const suffix of suffixes) {
      const msg = key + suffix;
      assert.equal(
        i18n.trMsg(msg),
        reference.trMsg(msg),
        'dictionary key + suffix parity: ' + JSON.stringify(msg)
      );
    }
  }

  const safeWord =
    Object.keys(EN).find(function (key) {
      return key && !/[{}]/.test(key) && !/[,;:·]/.test(key) && !/[\r\n\u2028\u2029]/.test(key);
    }) || Object.keys(EN)[0];
  assert.ok(safeWord, 'EN must contain a usable word for words() coverage');

  const captureValues = [
    'zzz_cap_154',
    '',
    '^[a-z]+$ (x) \\',
    'linea\nsiguiente',
    'fin\r\n',
    safeWord + ', zzz_154',
  ];

  // All template keys with dynamic captures, regex characters and line terminators.
  let instantiatedCount = 0;
  for (const key of keys) {
    if (!/\{\d\}/.test(key)) continue;
    instantiatedCount += 1;
    const msg = instantiate(key, captureValues);
    for (const suffix of suffixes) {
      const input = msg + suffix;
      assert.equal(
        i18n.trMsg(input),
        reference.trMsg(input),
        'instantiated template + suffix parity: ' + JSON.stringify(input)
      );
    }
  }
  assert.ok(instantiatedCount > 0, 'there must be parameterized template keys');

  const concrete = 'No existe esa clave';
  const generic = 'No existe {0}';
  assert.ok(Object.prototype.hasOwnProperty.call(EN_BACKEND, concrete));
  assert.ok(Object.prototype.hasOwnProperty.call(EN_BACKEND, generic));
  assert.ok(EN_BACKEND[generic].includes('{0}'));
  assert.equal(i18n.trMsg(concrete), EN_BACKEND[concrete]);

  const regexBraceKey = 'map debe cumplir ^[A-Za-z0-9_]{1,64}$.';
  assert.ok(Object.prototype.hasOwnProperty.call(EN_BACKEND, regexBraceKey));
  const regexVariant = 'map debe cumplir ^[A-Za-z0-9_]]].';

  const unknownOrdinary = 'mensaje desconocido ordinario zzz_154';
  const unknownMessages = [
    unknownOrdinary,
    '',
    ' ',
    'zzz .*+?^$()|[]\\ {1,64}',
    'zzz ^[a-z]+$ (x) \\',
    'No existe zzz_154',
    'No existe ',
    'No existe zzz_154\n',
    'No existe zzz_154\r\n',
    'No existe act-01, act-02',
    'No existe ' + safeWord + ', zzz_154',
    'Coordenada a=b fuera de [0, c].',
    "El vestuario 'zzz_154' no existe.",
    regexBraceKey,
    regexVariant,
    regexVariant + '\n',
  ];

  for (const msg of unknownMessages) {
    assert.equal(
      i18n.trMsg(msg),
      reference.trMsg(msg),
      'unknown/literal-regex/template parity: ' + JSON.stringify(msg)
    );
    if (msg === unknownOrdinary || msg === 'zzz .*+?^$()|[]\\ {1,64}' || msg === 'zzz ^[a-z]+$ (x) \\') {
      assert.equal(i18n.trMsg(msg), msg, 'unknown message must remain unchanged: ' + JSON.stringify(msg));
    }
  }

  const wordsArg = safeWord + ', zzz_154';
  const wordsMessage = 'No existe ' + wordsArg;
  assert.equal(i18n.trMsg(wordsMessage), reference.trMsg(wordsMessage));
  assert.equal(
    i18n.trMsg(wordsMessage),
    reference.fill(EN_BACKEND[generic], [reference.words(wordsArg)])
  );

  const coordKey = 'Coordenada {0}={1} fuera de [0, {2}].';
  assert.ok(Object.prototype.hasOwnProperty.call(EN_BACKEND, coordKey));
  const coordMessage = 'Coordenada a=b fuera de [0, c].';
  assert.equal(i18n.trMsg(coordMessage), reference.trMsg(coordMessage));
  assert.equal(
    i18n.trMsg(coordMessage),
    reference.fill(
      EN_BACKEND[coordKey],
      ['a', 'b', 'c'].map(function (value) {
        return reference.words(value);
      })
    )
  );

  // Warm ordinary fallback, then count real RegExp.exec calls in the VM.
  i18n.trMsg(unknownOrdinary);
  i18n.trMsg(unknownOrdinary);
  enRealm.execState.count = 0;
  assert.equal(i18n.trMsg(unknownOrdinary), reference.trMsg(unknownOrdinary));
  assert.equal(
    enRealm.execState.count,
    bracedKeys.length,
    'warmed ordinary fallback must test every braced/non-literal pattern once and no literal pattern'
  );

  const directKey = literalKeys.find(function (key) {
    return !EN_BACKEND[key].includes('{');
  });
  assert.ok(directKey, 'there must be a brace-free literal translation');
  enRealm.execState.count = 0;
  assert.equal(i18n.trMsg(directKey), reference.trMsg(directKey));
  assert.equal(enRealm.execState.count, 0, 'direct lookup must keep using zero regex executions');

  const esRealm = createRealm('es');
  const loadEsRealm = createTsLoader(esRealm.context);
  const esI18n = loadEsRealm(i18nPath);
  assert.equal(esI18n.LANG, 'es');
  esRealm.execState.count = 0;
  const spanishMessages = [
    concrete,
    generic,
    instantiate(generic, ['zzz\n']),
    unknownOrdinary,
    concrete + '\n',
    regexBraceKey,
  ];
  for (const msg of spanishMessages) {
    assert.equal(esI18n.trMsg(msg), msg, 'Spanish passthrough parity: ' + JSON.stringify(msg));
  }
  assert.equal(esRealm.execState.count, 0, 'Spanish passthrough must not run fallback regexes');
})();