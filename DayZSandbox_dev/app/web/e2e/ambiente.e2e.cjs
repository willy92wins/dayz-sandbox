"use strict";
// Guion del ambiente (brief plans/2026-12-02-m1-ambiente-brief.md §5.3 y §6): nieve y «Llevar el ambiente al juego».
// Lo corre app/tests/e2e_studio.py con DSBX_GUION=ambiente. Cada fila imprime «AMn OK».
// /api/env* se simula con page.route: el arnés no tiene mod.
const { chromium } = require("playwright");
const readline = require("readline");

const BASE = process.env.DSBX_URL;
const HUMAN_KEY = process.env.DSBX_HUMAN_KEY;
if (!BASE || !HUMAN_KEY) {
  console.error("FALLO: faltan DSBX_URL o DSBX_HUMAN_KEY");
  process.exit(2);
}

const ROW_ORDER = ["AM1", "AM2", "AM3", "AM4", "AM5"];
function resolveSelectedRows() {
  const raw = process.env.DSBX_ONLY;
  if (!raw || !raw.trim()) return ROW_ORDER.slice();
  const parts = raw.split(",").map((s) => s.trim().toUpperCase()).filter(Boolean);
  for (const p of parts) if (!ROW_ORDER.includes(p)) throw new Error("DSBX_ONLY: fila desconocida " + p);
  return ROW_ORDER.filter((r) => parts.includes(r));
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const rl = readline.createInterface({ input: process.stdin });
const waiters = [];
const ready = [];
rl.on("line", (line) => {
  let obj;
  try {
    obj = JSON.parse(line);
  } catch {
    return;
  }
  if (waiters.length) waiters.shift()(obj);
  else ready.push(obj);
});
function cmd(obj) {
  return new Promise((resolve) => {
    while (ready.length) ready.shift();
    waiters.push(resolve);
    process.stdout.write(JSON.stringify(obj) + "\n");
  });
}
function assert(cond, msg) {
  if (!cond) throw new Error(msg);
}

const consoleTexts = [];
const pageErrors = [];
function track(page) {
  page.on("console", (m) => consoleTexts.push(m.text()));
  page.on("pageerror", (err) => pageErrors.push(err && err.message ? err.message : String(err)));
}

// Peticiones POST /api/scene/ops de la página, con su cuerpo.
function countOps(page) {
  const c = { n: 0, bodies: [] };
  const fn = (req) => {
    if (req.method() === "POST" && new URL(req.url()).pathname === "/api/scene/ops") {
      c.n += 1;
      try {
        c.bodies.push(JSON.parse(req.postData() || "null"));
      } catch {
        c.bodies.push(null);
      }
    }
  };
  page.on("request", fn);
  c.stop = () => page.off("request", fn);
  return c;
}

// Backend nuevo (sin leases vivas de la fila anterior) sobre el mismo almacén, y ambiente sin nieve.
async function clearScene() {
  assert((await cmd({ cmd: "stop_backend" })).ok, "stop_backend");
  assert((await cmd({ cmd: "start_backend" })).ok, "start_backend");
  const snap = await cmd({ cmd: "snapshot" });
  if (snap.doc.ambiente && "nieve" in snap.doc.ambiente) {
    const r = await cmd({ cmd: "ai_ops", label: "Quitar nieve", ops: [{ name: "ambient.set", args: { nieve: null } }] });
    assert(r && r.ok, "quitar nieve: " + JSON.stringify(r));
  }
}

async function waitForSnap(predicate, desc, timeoutMs = 6000) {
  const deadline = Date.now() + timeoutMs;
  let last = null;
  while (Date.now() < deadline) {
    last = await cmd({ cmd: "snapshot" });
    if (last && last.ok && predicate(last)) return last;
    await sleep(100);
  }
  throw new Error("timeout esperando snapshot (" + desc + "): " + JSON.stringify(last && last.doc && last.doc.entities));
}

async function openStudio(browser, before) {
  const context = await browser.newContext({ locale: "es-ES", viewport: { width: 1280, height: 720 }, colorScheme: "dark" });
  if (before) await before(context);
  const page = await context.newPage();
  track(page);
  await page.goto(BASE + "/");
  const deadline = Date.now() + 15000;
  while (Date.now() < deadline) {
    if (await page.getByText("Conectado", { exact: true }).isVisible().catch(() => false)) break;
    if (await page.locator("#human-key").isVisible().catch(() => false)) {
      await page.locator("#human-key").fill(HUMAN_KEY);
      await page.getByRole("button", { name: "Entrar" }).click();
      break;
    }
    await sleep(100);
  }
  await page.getByText("Conectado", { exact: true }).waitFor({ state: "visible", timeout: 15000 });
  return { context, page };
}

async function activatePanel(page, panelId) {
  const panel = page.locator('[data-panel="' + panelId + '"]');
  if ((await panel.count()) > 0 && (await panel.first().isVisible().catch(() => false))) return panel.first();
  await page.locator('.dv-tab[data-tab-panel-id="' + panelId + '"]').first().click();
  await panel.first().waitFor({ state: "visible", timeout: 5000 });
  return panel.first();
}

async function switchMode(page, modeName) {
  const re = modeName === "rodaje" ? /^Rodaje\b/ : /^Escena\b/;
  await page.locator('[data-testid="barra-superior"] [role="group"] button', { hasText: re }).first().click();
  await page.waitForFunction((src) => {
    const rx = new RegExp(src);
    const b = Array.from(document.querySelectorAll('[data-testid="barra-superior"] [role="group"] button'))
      .find((el) => rx.test((el.textContent || "").trim()));
    return !!b && b.getAttribute("aria-pressed") === "true";
  }, re.source, { timeout: 5000 });
}

// Compara sin depender del orden de las claves de los objetos.
function canon(v) {
  if (Array.isArray(v)) return "[" + v.map(canon).join(",") + "]";
  if (v && typeof v === "object") return "{" + Object.keys(v).sort().map((k) => JSON.stringify(k) + ":" + canon(v[k])).join(",") + "}";
  return JSON.stringify(v);
}

// Simula /api/env*: guarda los POST y contesta con lo que diga `fake`.
function routeEnv(context, fake) {
  fake.posts = [];
  fake.gets = 0;
  return context.route("**/api/env**", async (route) => {
    const req = route.request();
    const path = new URL(req.url()).pathname;
    if (req.method() === "GET" && path === "/api/env") {
      fake.gets += 1;
      return route.fulfill({ status: 200, json: fake.state });
    }
    let body = null;
    try {
      body = JSON.parse(req.postData() || "null");
    } catch {
      body = null;
    }
    fake.posts.push({ path, body });
    const r = fake.reply || { status: 200, json: { ok: true, op_id: "op-" + fake.posts.length } };
    return route.fulfill({ status: r.status, json: r.json });
  });
}

const IDLE = { ok: true, env: null, age_ms: null, asked: null, match: null, diffs: [], last: null, in_flight: null };
const READ = { date: [2026, 9, 14, 6, 10], over_m: 350, fog_m: 120, rain_m: 0, wind_mmps: 3000, snow_m: 0, frozen: 1 };
function applied(match, diffs) {
  return {
    ok: true, env: READ, age_ms: 200,
    asked: { f2: 1, e_date: [2026, 9, 14, 6, 10], e_over_m: 350, e_fog_m: 120, e_rain_m: 0, e_wind_mmps: 3000, e_snow_m: -1 },
    match, diffs, last: { op_id: "op-1", verb: "env.apply", status: "done", reason: null }, in_flight: null,
  };
}

// Selecciona Ambiente en la Jerarquía y devuelve Propiedades.
async function ambientProps(page) {
  await switchMode(page, "escena");
  const tree = await activatePanel(page, "jerarquia");
  await tree.locator('[role="treeitem"][data-tree-id="ambiente"]').click();
  const props = await activatePanel(page, "propiedades");
  await props.locator("#f-amb-nieve-on").waitFor({ state: "visible", timeout: 5000 });
  return props;
}

async function juegoText(page) {
  return (await page.locator("[data-env-juego]").first().innerText()).replace(/\s+/g, " ").trim();
}

async function waitJuego(page, want, desc) {
  const deadline = Date.now() + 5000;
  let last = "";
  while (Date.now() < deadline) {
    last = await juegoText(page).catch(() => "");
    if (last === want) return last;
    await sleep(100);
  }
  throw new Error(desc + ": [data-env-juego] = '" + last + "', esperaba '" + want + "'");
}

// --- AM1 casilla apagada sin nieve ---------------------------------------------
async function AM1(browser) {
  await clearScene();
  const fake = { state: IDLE };
  const { context, page } = await openStudio(browser, (ctx) => routeEnv(ctx, fake));
  try {
    const props = await ambientProps(page);
    assert(!(await props.locator("#f-amb-nieve-on").isChecked()), "AM1(+): la casilla está encendida sin nieve");
    assert(await props.locator("#f-amb-nieve").isDisabled(), "AM1(+): el número de nieve está activo sin casilla");
    assert((await props.innerText()).includes("Controlar la nieve"), "AM1(+): falta «Controlar la nieve»");
    await waitJuego(page, "Sin aplicar", "AM1(+)");
    assert(fake.posts.length === 0, "AM1(-): abrir el inspector manda POST " + JSON.stringify(fake.posts));
  } finally {
    await context.close().catch(() => {});
  }
}

// --- AM2 encender y apagar la nieve ---------------------------------------------
async function AM2(browser) {
  await clearScene();
  const fake = { state: IDLE };
  const { context, page } = await openStudio(browser, (ctx) => routeEnv(ctx, fake));
  try {
    const props = await ambientProps(page);
    let ops = countOps(page);
    await props.locator("#f-amb-nieve-on").click();
    await waitForSnap((s) => s.doc.ambiente.nieve === 0, "AM2(+): nieve 0");
    await sleep(300);
    ops.stop();
    assert(ops.n === 1, "AM2(+): POST al encender != 1: " + ops.n);
    assert(canon(ops.bodies[0].ops) === canon([{ name: "ambient.set", args: { nieve: 0 } }]),
      "AM2(+): ops " + JSON.stringify(ops.bodies[0].ops));
    assert(await props.locator("#f-amb-nieve").isEnabled(), "AM2(+): el número no se activa");
    ops = countOps(page);
    await props.locator("#f-amb-nieve-on").click();
    await waitForSnap((s) => !("nieve" in s.doc.ambiente), "AM2(+): sin nieve");
    await sleep(300);
    ops.stop();
    assert(ops.n === 1, "AM2(+): POST al apagar != 1: " + ops.n);
    assert(canon(ops.bodies[0].ops) === canon([{ name: "ambient.set", args: { nieve: null } }]),
      "AM2(+): ops " + JSON.stringify(ops.bodies[0].ops));
    assert(await props.locator("#f-amb-nieve").isDisabled(), "AM2(-): el número sigue activo");
    assert(fake.posts.length === 0, "AM2(-): la casilla toca el juego " + JSON.stringify(fake.posts));
  } finally {
    await context.close().catch(() => {});
  }
}

// --- AM3 aplicar y comprobar ------------------------------------------------------
async function AM3(browser) {
  await clearScene();
  const fake = { state: IDLE };
  const snap = await cmd({ cmd: "snapshot" });
  const { context, page } = await openStudio(browser, (ctx) => routeEnv(ctx, fake));
  try {
    await ambientProps(page);
    await waitJuego(page, "Sin aplicar", "AM3(-) antes");
    const ops = countOps(page);
    fake.state = applied(true, []);
    await page.locator("#amb-apply").click();
    await waitJuego(page, "Aplicado y comprobado", "AM3(+)");
    ops.stop();
    assert(fake.posts.length === 1 && fake.posts[0].path === "/api/env/apply", "AM3(+): POST " + JSON.stringify(fake.posts));
    assert(canon(fake.posts[0].body) === canon({ doc_id: snap.doc.doc_id }), "AM3(+): cuerpo " + JSON.stringify(fake.posts[0].body));
    assert(ops.n === 0, "AM3(-): aplicar toca el documento");
    const g = fake.gets;
    await sleep(2300);
    assert(fake.gets >= g + 2, "AM3(+): no relee GET /api/env cada segundo (" + g + " -> " + fake.gets + ")");
  } finally {
    await context.close().catch(() => {});
  }
}

// --- AM4 no coincide --------------------------------------------------------------
async function AM4(browser) {
  await clearScene();
  const fake = { state: applied(false, ["lluvia", "nieve"]) };
  const { context, page } = await openStudio(browser, (ctx) => routeEnv(ctx, fake));
  try {
    await ambientProps(page);
    await page.locator("#amb-apply").click();
    await waitJuego(page, "Aplicado, pero no coincide: lluvia, nieve", "AM4(+)");
    fake.state = Object.assign(applied(true, []), { last: { op_id: "op-2", verb: "env.apply", status: "rejected", reason: "bad_args" } });
    await page.locator("#amb-apply").click();
    await waitJuego(page, "El juego no lo aceptó (bad_args)", "AM4(+) rechazo");
  } finally {
    await context.close().catch(() => {});
  }
}

// --- AM5 servidor sin conectar -----------------------------------------------------
async function AM5(browser) {
  await clearScene();
  const fake = { state: IDLE, reply: { status: 409, json: { ok: false, code: "server_not_ready", msg: "sin servidor" } } };
  const { context, page } = await openStudio(browser, (ctx) => routeEnv(ctx, fake));
  try {
    await ambientProps(page);
    await page.locator("#amb-apply").click();
    await waitJuego(page, "El servidor no está conectado", "AM5(+)");
    fake.reply = { status: 409, json: { ok: false, code: "env_busy", msg: "en curso" } };
    await page.locator("#amb-apply").click();
    await waitJuego(page, "Hay una orden de ambiente en curso", "AM5(+) ocupado");
  } finally {
    await context.close().catch(() => {});
  }
}

const RUNNERS = { AM1, AM2, AM3, AM4, AM5 };

async function main() {
  const rows = resolveSelectedRows();
  const browser = await chromium.launch({ headless: true });
  try {
    for (const id of rows) {
      await RUNNERS[id](browser);
      console.log(id + " OK");
    }
    assert(pageErrors.length === 0, "AM(-): errores de JS: " + pageErrors.join(" | "));
    assert(
      !consoleTexts.some((t) => t.includes("Content Security Policy") || t.includes("Refused to")),
      "AM(-): violación de CSP en consola"
    );
    console.log("AMBIENTE E2E OK (" + rows.join(",") + ")");
  } finally {
    await browser.close().catch(() => {});
  }
}

main().then(
  () => process.exit(0),
  (err) => {
    console.error("FALLO: " + (err && err.message ? err.message : String(err)));
    process.exit(1);
  }
);
