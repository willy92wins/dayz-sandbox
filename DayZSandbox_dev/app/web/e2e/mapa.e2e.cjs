"use strict";
// Guion del mapa 2D de Chernarus (D5).
// Lo corre app/tests/e2e_studio.py con DSBX_GUION=mapa. Cada fila imprime «MPn OK».
const { chromium } = require("playwright");
const readline = require("readline");

const BASE = process.env.DSBX_URL;
const HUMAN_KEY = process.env.DSBX_HUMAN_KEY;
if (!BASE || !HUMAN_KEY) {
  console.error("FALLO: faltan DSBX_URL o DSBX_HUMAN_KEY");
  process.exit(2);
}

const WORLD_M = 15360;
const ROW_ORDER = ["MP1", "MP2", "MP3", "MP4", "MP5", "MP6", "MP7"];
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
const externalRequests = [];
function track(page) {
  page.on("console", (m) => consoleTexts.push(m.text()));
  page.on("pageerror", (err) => pageErrors.push(err && err.message ? err.message : String(err)));
  page.on("request", (req) => {
    const u = req.url();
    if (u === "about:blank") return;
    if (!u.startsWith(BASE + "/") && u !== BASE) externalRequests.push(u);
  });
}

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

async function clearScene() {
  assert((await cmd({ cmd: "stop_backend" })).ok, "stop_backend");
  assert((await cmd({ cmd: "start_backend" })).ok, "start_backend");
  assert((await cmd({ cmd: "profile_write", text: null })).ok, "profile_write(null)");
  const snap = await cmd({ cmd: "snapshot" });
  const ops = [];
  for (const e of snap.doc.entities || []) {
    ops.push({ name: "entity.delete", target: e.id, args: {} });
  }
  for (const c of snap.doc.cameras || []) {
    ops.push({ name: "camera.delete", target: c.id, args: {} });
  }
  if (ops.length > 0) {
    const r = await cmd({ cmd: "ai_ops", label: "Limpiar escena", ops });
    assert(r && r.ok, "limpiar escena: " + JSON.stringify(r));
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

async function openStudio(browser) {
  const context = await browser.newContext({ viewport: { width: 1280, height: 720 }, colorScheme: "dark" });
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
  await page.waitForFunction(
    (src) => {
      const rx = new RegExp(src);
      const b = Array.from(document.querySelectorAll('[data-testid="barra-superior"] [role="group"] button'))
        .find((el) => rx.test((el.textContent || "").trim()));
      return !!b && b.getAttribute("aria-pressed") === "true";
    },
    re.source,
    { timeout: 5000 }
  );
}

async function waitMapReady(page) {
  const panel = page.locator('[data-panel="mapa"][data-map-ready="1"]').first();
  await panel.waitFor({ state: "visible", timeout: 10000 });
  await page.waitForFunction(() => {
    const w = document.querySelector('[data-panel="mapa"] [data-map-world="1"]');
    if (!w) return false;
    const r = w.getBoundingClientRect();
    return r.width > 50 && r.height > 50;
  }, null, { timeout: 5000 });
  return panel;
}

async function worldBox(page) {
  return page.locator('[data-panel="mapa"] [data-map-world="1"]').first().boundingBox();
}

async function viewportBox(page) {
  return page.locator('[data-panel="mapa"] [data-map-viewport="1"]').first().boundingBox();
}

function worldToClient(wBox, wx, wz) {
  return {
    x: wBox.x + (wx / WORLD_M) * wBox.width,
    y: wBox.y + ((WORLD_M - wz) / WORLD_M) * wBox.height,
  };
}

// --- MP1: el panel carga y data-map-ready=1 con y sin imagen ----------------------
async function MP1(browser) {
  await clearScene();
  // Sin imagen
  assert((await cmd({ cmd: "map_clear" })).ok, "map_clear");
  {
    const { context, page } = await openStudio(browser);
    try {
      const panel = await waitMapReady(page);
      assert((await panel.locator('[data-map-grid="1"]').count()) === 1, "MP1(sin imagen): falta rejilla");
      assert((await panel.locator("img").count()) === 0, "MP1(sin imagen): aparece <img> sin imagen");
    } finally {
      await context.close().catch(() => {});
    }
  }
  // Con imagen de prueba
  assert((await cmd({ cmd: "map_write" })).ok, "map_write");
  {
    const { context, page } = await openStudio(browser);
    try {
      const panel = await waitMapReady(page);
      const img = panel.locator('img[src="/api/map/image"]').first();
      await img.waitFor({ state: "visible", timeout: 5000 });
      const loaded = await img.evaluate((el) => el.complete && el.naturalWidth > 0);
      assert(loaded, "MP1(con imagen): la imagen del mapa no se cargó");
      // También funciona en Rodaje
      await switchMode(page, "rodaje");
      await waitMapReady(page);
    } finally {
      await context.close().catch(() => {});
    }
  }
}

// --- MP2: clic con un objeto armado crea la entidad a < 4 m del punto -------------
async function MP2(browser) {
  await clearScene();
  assert((await cmd({ cmd: "map_write" })).ok, "map_write");
  const { context, page } = await openStudio(browser);
  try {
    await waitMapReady(page);
    // Acercar con la rueda en el centro para que 1 px < 2 m (permite verificar < 4 m)
    const wb0 = await worldBox(page);
    assert(wb0, "MP2: falta worldBox");
    await page.mouse.move(wb0.x + wb0.width / 2, wb0.y + wb0.height / 2);
    for (let i = 0; i < 16; i++) {
      await page.mouse.wheel(0, -100);
    }
    await page.waitForFunction(() => {
      const w = document.querySelector('[data-panel="mapa"] [data-map-world="1"]');
      return !!w && w.getBoundingClientRect().width > 5000;
    }, null, { timeout: 5000 });

    await activatePanel(page, "anadir");
    await page.locator('[data-panel="anadir"] [data-cls="Barrel_Red"]').first().click();
    await page.waitForFunction(() => {
      const el = document.querySelector('[data-panel="anadir"] [data-cls="Barrel_Red"]');
      return !!el && el.getAttribute("aria-pressed") === "true";
    }, null, { timeout: 3000 });

    const wb = await worldBox(page);
    const vp = await viewportBox(page);
    assert(wb && vp, "MP2: falta caja del mapa");
    const targetX = 7740;
    const targetZ = 7620;
    const pt = worldToClient(wb, targetX, targetZ);
    assert(
      pt.x > vp.x + 2 && pt.x < vp.x + vp.width - 2 && pt.y > vp.y + 2 && pt.y < vp.y + vp.height - 2,
      "MP2: punto objetivo fuera del visor: " + JSON.stringify({ pt, vp })
    );

    await page.mouse.click(pt.x, pt.y);
    const snap1 = await waitForSnap((s) => s.doc.entities.length === 1, "MP2: entidad creada al clic");
    const ent1 = snap1.doc.entities[0];
    assert(ent1.cls === "Barrel_Red", "MP2: clase inesperada " + ent1.cls);
    const dx = Math.abs(ent1.x - targetX);
    const dz = Math.abs(ent1.z - targetZ);
    assert(
      dx < 4 && dz < 4,
      "MP2: coordenadas demasiado lejos (" + ent1.x + ", " + ent1.z + ") frente a (" + targetX + ", " + targetZ + ")"
    );

    // La web recibe el documento después que el backend y entonces enfoca Propiedades (cierra Añadir):
    // esperar a que el marcador de la entidad nueva esté en el mapa antes de volver a Añadir.
    await page.waitForFunction(
      (id) => !!document.querySelector('[data-panel="mapa"] [data-entity-id="' + id + '"]'),
      ent1.id,
      { timeout: 5000 }
    );
    await page.locator('[data-panel="propiedades"]').first().waitFor({ state: "visible", timeout: 5000 });

    // Ctrl+clic coloca y deja el objeto armado para seguir; clic derecho desarma
    await activatePanel(page, "anadir");
    await page.locator('[data-panel="anadir"] [data-cls="Barrel_Red"]').first().click();
    const wb2 = await worldBox(page);
    const pt2 = worldToClient(wb2, 7640, 7700);
    await page.keyboard.down("Control");
    await page.mouse.click(pt2.x, pt2.y);
    await page.keyboard.up("Control");
    await waitForSnap((s) => s.doc.entities.length === 2, "MP2: Ctrl+clic crea segunda entidad");
    // Sigue armado: otro clic coloca una tercera
    const pt3 = worldToClient(wb2, 7660, 7720);
    await page.mouse.click(pt3.x, pt3.y);
    await waitForSnap((s) => s.doc.entities.length === 3, "MP2: tercer clic tras Ctrl+clic");
  } finally {
    await context.close().catch(() => {});
  }
}

// --- MP3: arrastrar un marcador lo mueve (op entity.move en la cola) --------------
async function MP3(browser) {
  await clearScene();
  assert((await cmd({ cmd: "map_write" })).ok, "map_write");
  const rSeed = await cmd({
    cmd: "ai_ops",
    label: "Semilla MP3",
    ops: [{ name: "entity.add", args: { kind: "objeto", cls: "Barrel_Red", name: "Barril mapa", x: 7680, z: 7680, yaw: 0 } }],
  });
  assert(rSeed && rSeed.ok, "MP3: fallo al sembrar entidad");
  const eid = rSeed.created[0];

  const { context, page } = await openStudio(browser);
  try {
    await waitMapReady(page);
    const marker = page.locator('[data-panel="mapa"] [data-entity-id="' + eid + '"]').first();
    await marker.waitFor({ state: "visible", timeout: 5000 });

    // Seleccionar primero
    await marker.click();
    await page.waitForFunction(
      (id) => {
        const el = document.querySelector('[data-panel="mapa"] [data-entity-id="' + id + '"]');
        return !!el && el.getAttribute("aria-selected") === "true";
      },
      eid,
      { timeout: 3000 }
    );

    const mb = await marker.boundingBox();
    assert(mb, "MP3: sin boundingBox del marcador");
    const ops = countOps(page);
    const sx = mb.x + mb.width / 2;
    const sy = mb.y + mb.height / 2;
    await page.mouse.move(sx, sy);
    await page.mouse.down();
    await page.mouse.move(sx + 40, sy - 30, { steps: 6 });
    await page.mouse.up();

    const snap = await waitForSnap(
      (s) => {
        const e = s.doc.entities.find((item) => item.id === eid);
        return !!e && (e.x !== 7680 || e.z !== 7680);
      },
      "MP3: marcador movido"
    );
    ops.stop();

    const ent = snap.doc.entities.find((item) => item.id === eid);
    assert(ent && ent.x > 7680 && ent.z > 7680, "MP3: sentido de movimiento incorrecto: " + JSON.stringify(ent));
    const moveBody = ops.bodies.find(
      (b) => b && Array.isArray(b.ops) && b.ops.some((o) => o.name === "entity.move" && o.target === eid)
    );
    assert(moveBody, "MP3: no se envió op entity.move en /api/scene/ops: " + JSON.stringify(ops.bodies));
    assert(moveBody.label === "Mover Barril mapa", "MP3: etiqueta inesperada: " + moveBody.label);
  } finally {
    await context.close().catch(() => {});
  }
}

// --- MP4: clic fuera del mundo no crea nada ---------------------------------------
async function MP4(browser) {
  await clearScene();
  assert((await cmd({ cmd: "map_write" })).ok, "map_write");
  const { context, page } = await openStudio(browser);
  try {
    await waitMapReady(page);
    let vp = await viewportBox(page);
    let wb = await worldBox(page);
    assert(vp && wb, "MP4: faltan cajas del mapa");
    // Garantizar margen libre a la izquierda del mundo
    if (wb.x - vp.x < 12) {
      await page.mouse.move(vp.x + vp.width / 2, vp.y + vp.height / 2);
      await page.mouse.down();
      await page.mouse.move(vp.x + vp.width / 2 + 120, vp.y + vp.height / 2, { steps: 4 });
      await page.mouse.up();
      await sleep(100);
      wb = await worldBox(page);
    }
    assert(wb.x - vp.x >= 8, "MP4: sin zona fuera del mundo visible");

    await activatePanel(page, "anadir");
    await page.locator('[data-panel="anadir"] [data-cls="Barrel_Red"]').first().click();

    const ops = countOps(page);
    const outX = vp.x + Math.min(10, (wb.x - vp.x) / 2);
    const outY = vp.y + vp.height / 2;
    await page.mouse.click(outX, outY);
    await sleep(400);
    ops.stop();

    assert(ops.n === 0, "MP4: clic fuera del mundo envió POST /api/scene/ops (" + ops.n + ")");
    const snap = await cmd({ cmd: "snapshot" });
    assert(snap.doc.entities.length === 0, "MP4: clic fuera del mundo creó una entidad");
  } finally {
    await context.close().catch(() => {});
  }
}

// --- MP5: sin imagen se ve el aviso y la rejilla ----------------------------------
async function MP5(browser) {
  await clearScene();
  assert((await cmd({ cmd: "map_clear" })).ok, "map_clear");
  const { context, page } = await openStudio(browser);
  try {
    const panel = await waitMapReady(page);
    const notice = panel.locator('[data-map-notice="missing"]').first();
    await notice.waitFor({ state: "visible", timeout: 5000 });
    const txt = (await notice.innerText()).replace(/\s+/g, " ").trim();
    assert(
      txt.includes("Sin imagen del mapa.") && txt.includes("python tools/mapa_satelite.py"),
      "MP5: aviso incorrecto: " + txt
    );
    await panel.locator('[data-map-grid="1"]').first().waitFor({ state: "visible", timeout: 5000 });
    assert((await panel.locator("img").count()) === 0, "MP5: no debe haber <img> sin imagen");

    // Hover sobre la rejilla actualiza coordenadas y escala en la barra inferior
    const wb = await worldBox(page);
    assert(wb, "MP5: falta worldBox");
    await page.mouse.move(wb.x + wb.width / 2, wb.y + wb.height / 2);
    await sleep(100);
    const coordsTxt = (await panel.locator('[data-map-coords="1"]').innerText()).trim();
    const scaleTxt = (await panel.locator('[data-map-scale="1"]').innerText()).trim();
    assert(/^X \d+,\d · Z \d+,\d$/.test(coordsTxt), "MP5: barra de coordenadas inesperada: " + coordsTxt);
    assert(/m\/px$/.test(scaleTxt), "MP5: barra de escala inesperada: " + scaleTxt);
  } finally {
    await context.close().catch(() => {});
  }
}

// --- MP6: con objeto armado, arrastrar >3 px no crea entidad; clic quieto sí -------
async function MP6(browser) {
  await clearScene();
  assert((await cmd({ cmd: "map_write" })).ok, "map_write");
  const { context, page } = await openStudio(browser);
  try {
    await waitMapReady(page);
    await activatePanel(page, "anadir");
    await page.locator('[data-panel="anadir"] [data-cls="Barrel_Red"]').first().click();
    await page.waitForFunction(() => {
      const el = document.querySelector('[data-panel="anadir"] [data-cls="Barrel_Red"]');
      return !!el && el.getAttribute("aria-pressed") === "true";
    }, null, { timeout: 3000 });

    const wb = await worldBox(page);
    const vp = await viewportBox(page);
    assert(wb && vp, "MP6: faltan cajas del mapa");
    const start = worldToClient(wb, 7680, 7680);
    assert(
      start.x > vp.x + 4 && start.x < vp.x + vp.width - 4 &&
        start.y > vp.y + 4 && start.y < vp.y + vp.height - 4,
      "MP6: punto inicial fuera del visor: " + JSON.stringify({ start, vp })
    );

    const ops = countOps(page);
    await page.mouse.move(start.x, start.y);
    await page.mouse.down();
    await page.mouse.move(start.x + 60, start.y + 40, { steps: 6 });
    await page.mouse.up();
    await sleep(400);
    ops.stop();
    assert(ops.n === 0, "MP6: arrastre con objeto armado envió POST /api/scene/ops (" + ops.n + ")");
    const snap0 = await cmd({ cmd: "snapshot" });
    assert(snap0.doc.entities.length === 0, "MP6: arrastre con objeto armado creó una entidad");

    // Un clic sin moverse (> 3 px de tolerancia) sí coloca
    const wb2 = await worldBox(page);
    const clickPt = worldToClient(wb2, 7680, 7680);
    assert(
      clickPt.x > vp.x + 4 && clickPt.x < vp.x + vp.width - 4 &&
        clickPt.y > vp.y + 4 && clickPt.y < vp.y + vp.height - 4,
      "MP6: punto de clic fuera del visor: " + JSON.stringify({ clickPt, vp })
    );
    await page.mouse.click(clickPt.x, clickPt.y);
    const snap1 = await waitForSnap((s) => s.doc.entities.length === 1, "MP6: clic quieto crea entidad");
    assert(snap1.doc.entities[0].cls === "Barrel_Red", "MP6: clase inesperada " + snap1.doc.entities[0].cls);
  } finally {
    await context.close().catch(() => {});
  }
}

// --- MP7: dos clics rapidos con keepArmed distinto no se pisan --------------------
async function MP7(browser) {
  await clearScene();
  assert((await cmd({ cmd: "map_write" })).ok, "map_write");
  const { context, page } = await openStudio(browser);
  try {
    await waitMapReady(page);
    await activatePanel(page, "anadir");
    await page.locator('[data-panel="anadir"] [data-cls="Barrel_Red"]').first().click();
    await page.waitForFunction(() => {
      const el = document.querySelector('[data-panel="anadir"] [data-cls="Barrel_Red"]');
      return !!el && el.getAttribute("aria-pressed") === "true";
    }, null, { timeout: 3000 });

    const wb = await worldBox(page);
    const vp = await viewportBox(page);
    assert(wb && vp, "MP7: faltan cajas del mapa");
    const ptA = worldToClient(wb, 7600, 7700);
    const ptB = worldToClient(wb, 7720, 7540);
    for (const p of [ptA, ptB]) {
      assert(
        p.x > vp.x + 4 && p.x < vp.x + vp.width - 4 &&
          p.y > vp.y + 4 && p.y < vp.y + vp.height - 4,
        "MP7: punto fuera del visor: " + JSON.stringify({ p, vp })
      );
    }

    // Retrasar las respuestas de ops para que el segundo clic se encole antes de que confirme el primero
    let opsCount = 0;
    await page.route("**/api/scene/ops", async (route) => {
      if (route.request().method() === "POST") {
        opsCount += 1;
        const n = opsCount;
        await sleep(n === 1 ? 500 : 1500);
      }
      await route.continue();
    });

    // 1) Ctrl+clic (keepArmed=true), 2) clic normal inmediato (keepArmed=false)
    await page.mouse.move(ptA.x, ptA.y);
    await page.keyboard.down("Control");
    await page.mouse.click(ptA.x, ptA.y);
    await page.keyboard.up("Control");
    await page.mouse.click(ptB.x, ptB.y);

    await waitForSnap((s) => s.doc.entities.length === 1, "MP7: primer clic crea entidad", 8000);
    await sleep(400);
    const props = page.locator('[data-panel="propiedades"]').first();
    const propsVisibleTrasPrimero = await props.isVisible().catch(() => false);
    assert(
      !propsVisibleTrasPrimero,
      "MP7: el Ctrl+clic (keepArmed=true) abrió Propiedades: la opción del segundo clic pisó al primero"
    );

    const snap2 = await waitForSnap(
      (s) => s.doc.entities.length === 2,
      "MP7: segundo clic crea entidad",
      10000
    );
    assert(snap2.doc.entities.every((e) => e.cls === "Barrel_Red"), "MP7: clase inesperada");
    await props.waitFor({ state: "visible", timeout: 5000 });
  } finally {
    await context.close().catch(() => {});
  }
}

const RUNNERS = { MP1, MP2, MP3, MP4, MP5, MP6, MP7 };

async function main() {
  const rows = resolveSelectedRows();
  const browser = await chromium.launch({ headless: true });
  try {
    for (const id of rows) {
      await RUNNERS[id](browser);
      console.log(id + " OK");
    }
    assert(externalRequests.length === 0, "MP(-): peticiones externas: " + externalRequests.join(", "));
    assert(pageErrors.length === 0, "MP(-): errores de JS: " + pageErrors.join(" | "));
    assert(
      !consoleTexts.some((t) => t.includes("Content Security Policy") || t.includes("Refused to")),
      "MP(-): violación de CSP en consola"
    );
    console.log("MAPA E2E OK (" + rows.join(",") + ")");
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
