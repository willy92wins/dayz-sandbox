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
      const resolved = require.resolve('typescript', { paths: [base] });
      return require(resolved);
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

function createTsLoader(context, fixtureLiteral = false, fixtureConcrete = false) {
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
    let source = fs.readFileSync(absolute, 'utf8');
    if (fixtureLiteral && absolute === enPath) {
      const marker = 'export const EN_BACKEND: Record<string, string> = {';
      assert.ok(source.includes(marker));
      source = source.replace(marker, marker + " 'isolated literal fixture': 'fixture {0}',");
    }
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
    if (fixtureConcrete && absolute === enPath) {
      module.exports.EN_BACKEND['No existe esa clave'] = 'Missing key {0}';
    }
    return module.exports;
  }

  return load;
}

function makeReference(EN, EN_BACKEND) {
  const holes = function (template) {
    return template.split('{').length;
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
  const trMsg = function (msg) {
    for (const pair of patterns) {
      const match = pair[0].exec(msg);
      if (match) {
        return fill(pair[1], match.slice(1).map(words));
      }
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

  const reference = makeReference(EN, EN_BACKEND);
  const staticKeys = keys.filter(function (key) {
    return !key.includes('{') && !key.includes('}');
  });
  const bracedKeys = keys.filter(function (key) {
    return key.includes('{') || key.includes('}');
  });
  assert.ok(staticKeys.length > 0, 'there must be no-brace literal keys');
  assert.ok(bracedKeys.length > 0, 'there must be braced/template keys');
  assert.equal(staticKeys.length + bracedKeys.length, keys.length);

  function checkLiteralKeys(label, messages, dictionary, referenceMessages, execState) {
    const literalKeys = Object.keys(dictionary).filter(function (key) {
      return !key.includes('{') && !key.includes('}');
    });
    assert.ok(literalKeys.length > 0, label + ': there must be no-brace literal keys');
    const measuredKeys = literalKeys.filter(function (key) {
      return !dictionary[key].includes('{');
    });

    // Compare ALL no-brace literal keys to baseline reference semantics,
    // including values with an opening brace: R2 fills with [] and preserves fill().
    for (const key of literalKeys) {
      assert.equal(
        messages.trMsg(key),
        referenceMessages.trMsg(key),
        label + ' literal baseline parity: ' + key
      );
    }

    // Warm the lazy pattern table once, then measure only literal keys whose
    // translation lacks an opening brace.
    messages.trMsg('No existe zzz_calor_154');
    execState.count = 0;
    for (const key of measuredKeys) {
      assert.equal(
        messages.trMsg(key),
        referenceMessages.trMsg(key),
        label + ' warmed literal baseline parity: ' + key
      );
    }
    assert.equal(
      execState.count,
      0,
      label + ' warmed EN pass over ' + measuredKeys.length +
        ' no-brace literal keys with brace-free translations must use zero RegExp.exec calls'
    );
    return { literalKeys: literalKeys.length, measuredKeys: measuredKeys.length };
  }

  const shippedLiteralCounts = checkLiteralKeys(
    'shipped EN_BACKEND',
    i18n,
    EN_BACKEND,
    reference,
    enRealm.execState
  );

  // Every braced key, including the literal regex key with {1,64}, must stay
  // on the existing ordered regex path.
  for (const key of bracedKeys) {
    const message = instantiate(key, ['zzz_valor_0_154', 'zzz_valor_1_154', 'zzz_valor_2_154', 'zzz_valor_3_154']);
    assert.equal(i18n.trMsg(message), reference.trMsg(message), 'braced/template parity: ' + key);
  }
  const regexBracesKey = 'map debe cumplir ^[A-Za-z0-9_]{1,64}$.';
  assert.ok(Object.prototype.hasOwnProperty.call(EN_BACKEND, regexBracesKey), 'expected regex-brace literal key');
  enRealm.execState.count = 0;
  assert.equal(
    i18n.trMsg(regexBracesKey),
    reference.trMsg(regexBracesKey),
    'literal key with regex braces must keep baseline regex-path semantics'
  );
  assert.ok(enRealm.execState.count > 0, 'braced literal key must not take the literal early path');

  const exactTemplateKey = 'No existe {0}';
  assert.ok(Object.prototype.hasOwnProperty.call(EN_BACKEND, exactTemplateKey));
  enRealm.execState.count = 0;
  assert.equal(i18n.trMsg(exactTemplateKey), reference.trMsg(exactTemplateKey));
  assert.ok(enRealm.execState.count > 0, 'own key with braces must still use template matching');

  const concreteKey = 'No existe esa clave';
  const genericKey = 'No existe {0}';
  assert.ok(Object.prototype.hasOwnProperty.call(EN_BACKEND, concreteKey));
  assert.ok(Object.prototype.hasOwnProperty.call(EN_BACKEND, genericKey));
  assert.ok(EN_BACKEND[genericKey].includes('{0}'));
  const CAP = 'zzz_captura_154';
  assert.equal(Object.prototype.hasOwnProperty.call(EN, CAP), false);
  function expectedGeneric(arg) {
    return EN_BACKEND[genericKey].split('{0}').join(arg);
  }

  // Concrete template wins over generic, unknown text wins nothing.
  assert.equal(i18n.trMsg(concreteKey), reference.fill(EN_BACKEND[concreteKey], []));
  assert.equal(i18n.trMsg('No existe ' + CAP), expectedGeneric(CAP));
  assert.equal(i18n.trMsg('No existe ' + CAP), reference.trMsg('No existe ' + CAP));

  // Trailing newline semantics of the anchored regex are unchanged.
  assert.equal(i18n.trMsg(concreteKey + '\n'), expectedGeneric('esa clave\n'));
  assert.equal(i18n.trMsg(concreteKey + '\n'), reference.trMsg(concreteKey + '\n'));
  assert.equal(i18n.trMsg('No existe ' + CAP + '\n'), expectedGeneric(CAP + '\n'));
  assert.equal(i18n.trMsg('No existe ' + CAP + '\n'), reference.trMsg('No existe ' + CAP + '\n'));
  const leadingNewline = '\n' + concreteKey;
  assert.equal(i18n.trMsg(leadingNewline), leadingNewline);
  assert.equal(i18n.trMsg(leadingNewline), reference.trMsg(leadingNewline));
  const noTrailing = 'zzz_desconocido_154\n';
  assert.equal(i18n.trMsg(noTrailing), noTrailing);
  assert.equal(i18n.trMsg(noTrailing), reference.trMsg(noTrailing));

  // Empty capture, internal newline, malformed braces, empty/unknown input.
  assert.equal(i18n.trMsg('No existe '), expectedGeneric(''));
  assert.equal(i18n.trMsg('No existe '), reference.trMsg('No existe '));
  const withNewline = 'zzz_a_154\nzzz_b_154';
  assert.equal(i18n.trMsg('No existe ' + withNewline), expectedGeneric(withNewline));
  assert.equal(i18n.trMsg('No existe ' + withNewline), reference.trMsg('No existe ' + withNewline));
  const unknownSamples = ['', 'zzz_desconocido_154', 'zzz_{desconocido}_154', '{{{zzz_154}}}', 'No existe {0'];
  for (const sample of unknownSamples) {
    assert.equal(i18n.trMsg(sample), reference.trMsg(sample), 'edge reference parity: ' + JSON.stringify(sample));
  }

  // Inherited Object.prototype names are not own EN_BACKEND keys.
  const inheritedNames = [
    'toString',
    'toLocaleString',
    'valueOf',
    'hasOwnProperty',
    'isPrototypeOf',
    'propertyIsEnumerable',
    'constructor',
    '__proto__',
    '__defineGetter__',
    '__lookupGetter__',
  ];
  for (const name of inheritedNames) {
    assert.equal(i18n.trMsg(name), name, 'inherited property control: ' + name);
    assert.equal(i18n.trMsg(name), reference.trMsg(name));
  }

  // Word substitutions still apply to captures.
  const wordKeys = Object.keys(EN)
    .filter(function (key) {
      return (
        key.length > 0 &&
        typeof EN[key] === 'string' &&
        EN[key] !== key &&
        key.trim() === key &&
        EN[key].trim() === EN[key] &&
        !/[,;:·]/.test(key) &&
        !/[,;:·]/.test(EN[key]) &&
        !/[{}]/.test(key) &&
        !/[{}]/.test(EN[key])
      );
    })
    .sort(function (a, b) {
      return a.length - b.length;
    });
  assert.ok(wordKeys.length >= 2, 'genuine EN must provide word-substitution keys');
  const wordKeyA = wordKeys[0];
  const wordKeyB = wordKeys[1];
  const unknownWord = 'zzz_palabra_desconocida_154';
  for (const separator of [', ', '; ', ': ', '· ']) {
    const composed = wordKeyA + separator + wordKeyB;
    const mapped = EN[wordKeyA] + separator + EN[wordKeyB];
    const message = 'No existe ' + composed;
    assert.equal(i18n.trMsg(message), EN_BACKEND[genericKey].split('{0}').join(mapped));
    assert.equal(i18n.trMsg(message), reference.trMsg(message));
  }
  const mixedWords = wordKeyA + ', ' + unknownWord;
  assert.equal(
    i18n.trMsg('No existe ' + mixedWords),
    EN_BACKEND[genericKey].split('{0}').join(EN[wordKeyA] + ', ' + unknownWord)
  );
  assert.equal(i18n.trMsg('No existe ' + mixedWords), reference.trMsg('No existe ' + mixedWords));

  // UI tr fill: static, formatted, empty/missing/extra args, unknown fallback.
  const uiKeys = Object.keys(EN);
  const staticUiKey = uiKeys.find(function (key) {
    return typeof EN[key] === 'string' && !/\{\d\}/.test(EN[key]);
  });
  assert.notEqual(staticUiKey, undefined, 'EN must have a static UI key');
  assert.equal(i18n.tr(staticUiKey), EN[staticUiKey]);
  const fillableUiKey = uiKeys.find(function (key) {
    return typeof EN[key] === 'string' && /\{0\}/.test(EN[key]) && !/\{[1-9]\}/.test(EN[key]);
  });
  assert.notEqual(fillableUiKey, undefined, 'EN must have a single-placeholder UI key');
  const uiTemplate = EN[fillableUiKey];
  assert.equal(i18n.tr(fillableUiKey, 'zzz_arg_154'), uiTemplate.split('{0}').join('zzz_arg_154'));
  assert.equal(i18n.tr(fillableUiKey, ''), uiTemplate.split('{0}').join(''));
  assert.equal(i18n.tr(fillableUiKey), uiTemplate.split('{0}').join('undefined'));
  assert.equal(i18n.tr(fillableUiKey, 'zzz_arg_154', 'zzz_extra_154'), uiTemplate.split('{0}').join('zzz_arg_154'));
  assert.equal(i18n.tr('zzz_clave_desconocida_{0}', 'zzz_arg_154'), 'zzz_clave_desconocida_zzz_arg_154');
  assert.equal(i18n.decimal('1.5'), '1.5');

  // ES bypass: trMsg returns the original message before any key lookup/regex.
  const esRealm = createRealm('es');
  const loadEsRealm = createTsLoader(esRealm.context);
  const esI18n = loadEsRealm(i18nPath);
  assert.equal(esI18n.LANG, 'es');
  esRealm.execState.count = 0;
  for (const key of keys) {
    assert.equal(esI18n.trMsg(key), key, 'ES bypass dictionary key: ' + key);
  }
  const esMessages = [
    concreteKey,
    concreteKey + '\n',
    'No existe ' + CAP,
    noTrailing,
    '',
    'zzz_{desconocido}_154',
    'toString',
    '__proto__',
    'constructor',
  ];
  for (const message of esMessages) {
    assert.equal(esI18n.trMsg(message), message, 'ES bypass message: ' + JSON.stringify(message));
  }
  assert.equal(esRealm.execState.count, 0, 'ES trMsg must spend zero RegExp.exec calls');
  assert.equal(esI18n.tr('zzz_es_{0}', 'zzz_arg_154'), 'zzz_es_zzz_arg_154');
  assert.equal(esI18n.decimal('1.5'), '1,5');

  const futureRealm = createRealm('en');
  const futureLoad = createTsLoader(futureRealm.context, true);
  const futureEnModule = futureLoad(enPath);
  const futureI18n = futureLoad(i18nPath);
  assert.equal(futureI18n.LANG, 'en');
  assert.ok(
    Object.prototype.hasOwnProperty.call(futureEnModule.EN_BACKEND, 'isolated literal fixture'),
    'future fixture must expose the isolated literal key'
  );
  assert.equal(
    futureI18n.trMsg('isolated literal fixture'),
    'fixture undefined',
    'literal-key translation with an unmatched placeholder preserves baseline fill semantics'
  );
  const futureReference = makeReference(futureEnModule.EN, futureEnModule.EN_BACKEND);
  const futureLiteralCounts = checkLiteralKeys(
    'future EN_BACKEND fixture',
    futureI18n,
    futureEnModule.EN_BACKEND,
    futureReference,
    futureRealm.execState
  );

  const concreteFixtureRealm = createRealm('en');
  const concreteFixtureLoad = createTsLoader(concreteFixtureRealm.context, false, true);
  const concreteFixtureEn = concreteFixtureLoad(enPath);
  const concreteFixtureI18n = concreteFixtureLoad(i18nPath);
  assert.equal(concreteFixtureI18n.LANG, 'en');
  assert.equal(concreteFixtureEn.EN_BACKEND[concreteKey], 'Missing key {0}');
  const concreteFixtureReference = makeReference(concreteFixtureEn.EN, concreteFixtureEn.EN_BACKEND);
  assert.equal(
    concreteFixtureI18n.trMsg(concreteKey),
    concreteFixtureReference.fill(concreteFixtureEn.EN_BACKEND[concreteKey], []),
    'concrete literal key expected via fill with empty captures'
  );
  assert.equal(concreteFixtureI18n.trMsg(concreteKey), 'Missing key undefined');
  assert.equal(
    concreteFixtureI18n.trMsg('No existe ' + CAP),
    concreteFixtureReference.fill(concreteFixtureEn.EN_BACKEND[genericKey], [CAP]),
    'generic precedence expected via capture fill'
  );
  assert.notEqual(
    concreteFixtureI18n.trMsg(concreteKey),
    concreteFixtureI18n.trMsg('No existe ' + CAP),
    'concrete exact and generic precedence outputs must be distinct'
  );
  const concreteFixtureCounts = checkLiteralKeys(
    'concrete fixture EN_BACKEND',
    concreteFixtureI18n,
    concreteFixtureEn.EN_BACKEND,
    concreteFixtureReference,
    concreteFixtureRealm.execState
  );
  assert.ok(
    concreteFixtureCounts.measuredKeys < concreteFixtureCounts.literalKeys,
    'concrete fixture placeholder value must stay out of warmed brace-free zero-exec measurement'
  );

  console.log(
    'i18n trMsg checks passed: ' +
      keys.length +
      ' EN_BACKEND keys (' +
      staticKeys.length +
      ' no-brace literals, ' +
      shippedLiteralCounts.measuredKeys +
      ' brace-free literal translations measured for zero warmed RegExp.exec calls; future fixture: ' +
      futureLiteralCounts.literalKeys +
      ' literal keys, ' +
      futureLiteralCounts.measuredKeys +
      ' measured), templates/braces/newlines/unknown/inherited/words/ES bypass'
  );
})();
