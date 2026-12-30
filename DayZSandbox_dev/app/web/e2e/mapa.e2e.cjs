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
const ROW_ORDER = ["MP1", "MP2", "MP3", "MP4", "MP5", "MP6", "MP7", "MP8", "MP9", "MP10", "MP11", "MP12", "MP13", "MP14", "MP15", "MP16", "MP17"];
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

async function openStudio(browser, beforeGoto) {
  const context = await browser.newContext({ locale: "es-ES", viewport: { width: 1280, height: 720 }, colorScheme: "dark" });
  const page = await context.newPage();
  track(page);
  if (beforeGoto) await beforeGoto(page);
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
      const img = panel.locator('img.map-img[src^="/api/map/image"]').first();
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
    assert(await panel.locator("[data-map-grid]").getAttribute("viewBox") === "0 0 15360 15360", "MP5: default extent");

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

  // The missing-image response may still carry an authoritative live world extent.
  for (const [size, expected] of [[12800, 12800], ["12800", 15360]]) {
    let calls = 0;
    const variant = await openStudio(browser, async (p) => {
      await p.route("**/api/map", async (route) => {
        calls++;
        await route.fulfill({
          status: 404,
          contentType: "application/json",
          body: JSON.stringify({ ok: false, code: "map_missing", world_size_m: size }),
        });
      });
    });
    try {
      const panel = await waitMapReady(variant.page);
      const grid = panel.locator("[data-map-grid]");
      assert(await grid.getAttribute("viewBox") === `0 0 ${expected} ${expected}`, "MP5: missing-image extent");
      assert(await panel.locator("img").count() === 0, "MP5: missing imagery still shows an image");
      const wb = await worldBox(variant.page);
      const vp = await viewportBox(variant.page);
      const fit = Math.min(vp.width, vp.height) * 0.96;
      if (typeof size === "number") assert(Math.abs(wb.width - fit) < 3 && Math.abs(wb.height - fit) < 3, "MP5: incorrect known-extent fit " + JSON.stringify({size,expected,wb,vp,fit}));
      assert(Math.abs(wb.x + wb.width / 2 - vp.x - vp.width / 2) < 3 &&
             Math.abs(wb.y + wb.height / 2 - vp.y - vp.height / 2) < 3, "MP5: incorrect center");
      await variant.page.mouse.move(wb.x + wb.width / 2, wb.y + wb.height / 2);
      const coords = await panel.locator("[data-map-coords]").innerText();
      const values = coords.match(/\d+(?:,\d+)?/g)?.map(v => Number(v.replace(",", "."))) || [];
      assert(values.length === 2 && values.every(v => Math.abs(v - expected / 2) < 60), "MP5: incorrect world coordinates " + coords);
      assert(calls === 1, "MP5: unexpected repeated map request");
    } finally {
      await variant.context.close().catch(() => {});
    }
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

// --- MP8: multipuntero o botón derecho durante gesto armado no colocan (P1 a) -----
async function MP8(browser) {
  await clearScene();
  assert((await cmd({ cmd: "map_write" })).ok, "map_write");
  const { context, page } = await openStudio(browser);
  try {
    await waitMapReady(page);
    await activatePanel(page, "anadir");
    const armBarrel = async () => {
      const btn = page.locator('[data-panel="anadir"] [data-cls="Barrel_Red"]').first();
      if ((await btn.getAttribute("aria-pressed")) !== "true") {
        await btn.click();
      }
      await page.waitForFunction(() => {
        const el = document.querySelector('[data-panel="anadir"] [data-cls="Barrel_Red"]');
        return !!el && el.getAttribute("aria-pressed") === "true";
      }, null, { timeout: 3000 });
    };
    await armBarrel();

    const wb = await worldBox(page);
    const vp = await viewportBox(page);
    assert(wb && vp, "MP8: faltan cajas del mapa");
    const ptA = worldToClient(wb, 7600, 7700);
    const ptB = worldToClient(wb, 7760, 7540);
    for (const p of [ptA, ptB]) {
      assert(
        p.x > vp.x + 4 && p.x < vp.x + vp.width - 4 &&
          p.y > vp.y + 4 && p.y < vp.y + vp.height - 4,
        "MP8: punto fuera del visor: " + JSON.stringify({ p, vp })
      );
    }

    // 1) Multipuntero: dedo 1 baja, dedo 2 baja en otro sitio, dedo 1 sube mientras dedo 2 sigue apoyado
    const ops1 = countOps(page);
    await page.evaluate(({ a, b }) => {
      const el = document.querySelector('[data-panel="mapa"] [data-map-viewport="1"]');
      el.dispatchEvent(new PointerEvent("pointerdown", {
        bubbles: true, cancelable: true, pointerId: 1, button: 0, buttons: 1, isPrimary: true,
        clientX: a.x, clientY: a.y,
      }));
      el.dispatchEvent(new PointerEvent("pointerdown", {
        bubbles: true, cancelable: true, pointerId: 2, button: 0, buttons: 1, isPrimary: false,
        clientX: b.x, clientY: b.y,
      }));
      window.dispatchEvent(new PointerEvent("pointerup", {
        bubbles: true, cancelable: true, pointerId: 1, button: 0, buttons: 0, isPrimary: true,
        clientX: a.x, clientY: a.y,
      }));
      window.dispatchEvent(new PointerEvent("pointerup", {
        bubbles: true, cancelable: true, pointerId: 2, button: 0, buttons: 0, isPrimary: false,
        clientX: b.x, clientY: b.y,
      }));
    }, { a: ptA, b: ptB });
    await sleep(350);
    ops1.stop();
    assert(ops1.n === 0, "MP8(multipuntero): envió POST /api/scene/ops (" + ops1.n + ")");
    const snap1 = await cmd({ cmd: "snapshot" });
    assert(snap1.doc.entities.length === 0, "MP8(multipuntero): creó una entidad");

    // 2) Secuencia izquierdo abajo -> derecho abajo -> izquierdo arriba -> derecho arriba
    await armBarrel();
    const ops2 = countOps(page);
    await page.mouse.move(ptA.x, ptA.y);
    await page.mouse.down({ button: "left" });
    await page.mouse.down({ button: "right" });
    await page.mouse.up({ button: "left" });
    await page.mouse.up({ button: "right" });
    await sleep(350);
    ops2.stop();
    assert(ops2.n === 0, "MP8(botón derecho): envió POST /api/scene/ops (" + ops2.n + ")");
    const snap2 = await cmd({ cmd: "snapshot" });
    assert(snap2.doc.entities.length === 0, "MP8(botón derecho): creó una entidad");

    // 3) Anti-vacuidad: tras rearmar, un clic limpio con un solo puntero sí coloca
    await armBarrel();
    await page.mouse.click(ptA.x, ptA.y);
    const snap3 = await waitForSnap((s) => s.doc.entities.length === 1, "MP8: clic limpio coloca");
    assert(snap3.doc.entities[0].cls === "Barrel_Red", "MP8: clase inesperada " + snap3.doc.entities[0].cls);
  } finally {
    await context.close().catch(() => {});
  }
}

// --- MP11: con el primer dedo apoyado, retocar con el segundo no coloca (P1 de Sol, r2) ---
async function MP11(browser) {
  await clearScene();
  assert((await cmd({ cmd: "map_write" })).ok, "map_write");
  const { context, page } = await openStudio(browser);
  try {
    await waitMapReady(page);
    await activatePanel(page, "anadir");
    const btn = page.locator('[data-panel="anadir"] [data-cls="Barrel_Red"]').first();
    if ((await btn.getAttribute("aria-pressed")) !== "true") await btn.click();
    await page.waitForFunction(() => {
      const el = document.querySelector('[data-panel="anadir"] [data-cls="Barrel_Red"]');
      return !!el && el.getAttribute("aria-pressed") === "true";
    }, null, { timeout: 3000 });
    const wb = await worldBox(page);
    assert(wb, "MP11: falta la caja del mapa");
    const ptA = worldToClient(wb, 7600, 7700);
    const ptB = worldToClient(wb, 7760, 7540);
    const ops = countOps(page);
    const pe = (type, id, primary, p, buttons) => ({
      type, init: {
        bubbles: true, cancelable: true, pointerId: id, pointerType: "touch", button: 0,
        buttons, isPrimary: primary, clientX: p.x, clientY: p.y,
      },
    });
    // Dedo 1 abajo, dedo 2 abajo (cancela), dedo 2 arriba, dedo 2 abajo y arriba otra vez,
    // con el dedo 1 todavía apoyado; al final se levanta el dedo 1.
    await page.evaluate(({ steps }) => {
      const el = document.querySelector('[data-panel="mapa"] [data-map-viewport="1"]');
      for (const s of steps) {
        const target = s.type === "pointerdown" ? el : window;
        target.dispatchEvent(new PointerEvent(s.type, s.init));
      }
    }, { steps: [
      pe("pointerdown", 11, true, ptA, 1),
      pe("pointerdown", 12, false, ptB, 1),
      pe("pointerup", 12, false, ptB, 0),
      pe("pointerdown", 12, false, ptB, 1),
      pe("pointerup", 12, false, ptB, 0),
      pe("pointerup", 11, true, ptA, 0),
    ] });
    await sleep(350);
    ops.stop();
    assert(ops.n === 0, "MP11: retocar con el primer dedo apoyado envió POST /api/scene/ops (" + ops.n + ")");
    const snap = await cmd({ cmd: "snapshot" });
    assert(snap.doc.entities.length === 0, "MP11: creó una entidad");
    // Anti-vacuidad: un toque limpio de un solo dedo sí coloca.
    await page.evaluate(({ steps }) => {
      const el = document.querySelector('[data-panel="mapa"] [data-map-viewport="1"]');
      for (const s of steps) {
        const target = s.type === "pointerdown" ? el : window;
        target.dispatchEvent(new PointerEvent(s.type, s.init));
      }
    }, { steps: [pe("pointerdown", 21, true, ptA, 1), pe("pointerup", 21, true, ptA, 0)] });
    await waitForSnap((s) => s.doc.entities.length === 1, "MP11: toque limpio coloca");
  } finally {
    await context.close().catch(() => {});
  }
}

// --- MP9: soltar fuera del visor ampliado (< 3 px) no crea entidad (P1 b) ----------
async function MP9(browser) {
  await clearScene();
  assert((await cmd({ cmd: "map_write" })).ok, "map_write");
  const { context, page } = await openStudio(browser);
  try {
    await waitMapReady(page);
    const wb0 = await worldBox(page);
    assert(wb0, "MP9: falta worldBox");
    await page.mouse.move(wb0.x + wb0.width / 2, wb0.y + wb0.height / 2);
    for (let i = 0; i < 16; i++) {
      await page.mouse.wheel(0, -100);
    }
    await page.waitForFunction(() => {
      const w = document.querySelector('[data-panel="mapa"] [data-map-world="1"]');
      const v = document.querySelector('[data-panel="mapa"] [data-map-viewport="1"]');
      if (!w || !v) return false;
      const wr = w.getBoundingClientRect();
      const vr = v.getBoundingClientRect();
      return wr.left < vr.left - 50 && wr.right > vr.right + 50;
    }, null, { timeout: 5000 });

    await activatePanel(page, "anadir");
    await page.locator('[data-panel="anadir"] [data-cls="Barrel_Red"]').first().click();
    await page.waitForFunction(() => {
      const el = document.querySelector('[data-panel="anadir"] [data-cls="Barrel_Red"]');
      return !!el && el.getAttribute("aria-pressed") === "true";
    }, null, { timeout: 3000 });

    const vp = await viewportBox(page);
    const wb = await worldBox(page);
    assert(vp && wb, "MP9: faltan cajas del mapa");
    assert(
      wb.y < vp.y - 20 && wb.y + wb.height > vp.y + vp.height + 20,
      "MP9: el mundo no desborda el visor en vertical"
    );
    const midX = vp.x + vp.width / 2;

    // Pulsar a 1 px dentro del borde inferior (sobre el visor), mover 2 px hacia fuera (sobre la barra) y soltar
    const ops = countOps(page);
    await page.mouse.move(midX, vp.y + vp.height - 1);
    await page.mouse.down();
    await page.mouse.move(midX, vp.y + vp.height + 1);
    await page.mouse.up();
    await sleep(350);

    // También por el borde superior (1 px dentro -> 1 px fuera)
    await page.mouse.move(midX, vp.y + 1);
    await page.mouse.down();
    await page.mouse.move(midX, vp.y - 1);
    await page.mouse.up();
    await sleep(350);
    ops.stop();

    assert(ops.n === 0, "MP9: soltar fuera del visor envió POST /api/scene/ops (" + ops.n + ")");
    const snap0 = await cmd({ cmd: "snapshot" });
    assert(snap0.doc.entities.length === 0, "MP9: soltar fuera del visor creó una entidad");

    // Anti-vacuidad: un clic dentro del visor sí coloca
    await page.mouse.click(midX, vp.y + vp.height / 2);
    const snap1 = await waitForSnap((s) => s.doc.entities.length === 1, "MP9: clic dentro coloca");
    assert(snap1.doc.entities[0].cls === "Barrel_Red", "MP9: clase inesperada " + snap1.doc.entities[0].cls);
  } finally {
    await context.close().catch(() => {});
  }
}

// --- MP10: desarmado/cambio, buttons===0, dragging sustituido y keepArmed con 503 --
async function MP10(browser) {
  await clearScene();
  assert((await cmd({ cmd: "map_write" })).ok, "map_write");
  const rSeed = await cmd({
    cmd: "ai_ops",
    label: "Semilla MP10",
    ops: [{ name: "entity.add", args: { kind: "objeto", cls: "Barrel_Red", name: "Barril fijo", x: 7680, z: 7680, yaw: 0 } }],
  });
  assert(rSeed && rSeed.ok, "MP10: fallo al sembrar entidad");
  const seedId = rSeed.created[0];

  const { context, page } = await openStudio(browser);
  try {
    await waitMapReady(page);
    await activatePanel(page, "anadir");

    // 1) Sustituir un arrastre de entidad por un gesto armado limpia la previsualización (.dragging)
    const marker = page.locator('[data-panel="mapa"] [data-entity-id="' + seedId + '"]').first();
    await marker.waitFor({ state: "visible", timeout: 5000 });
    const mb = await marker.boundingBox();
    assert(mb, "MP10: falta boundingBox del marcador");
    const msx = mb.x + mb.width / 2;
    const msy = mb.y + mb.height / 2;
    await page.evaluate(({ id, x, y }) => {
      const m = document.querySelector('[data-panel="mapa"] [data-entity-id="' + id + '"]');
      m.dispatchEvent(new PointerEvent("pointerdown", {
        bubbles: true, cancelable: true, pointerId: 10, button: 0, buttons: 1, isPrimary: true,
        clientX: x, clientY: y,
      }));
      window.dispatchEvent(new PointerEvent("pointermove", {
        bubbles: true, cancelable: true, pointerId: 10, button: -1, buttons: 1, isPrimary: true,
        clientX: x + 40, clientY: y,
      }));
    }, { id: seedId, x: msx, y: msy });
    const draggingBefore = await marker.evaluate((el) => el.classList.contains("dragging"));
    assert(draggingBefore, "MP10: el marcador no entró en estado dragging");

    // Armar un objeto sin lanzar pointerup en window e iniciar gesto armado en el visor:
    // debe cancelar la previsualización del marcador (.dragging)
    await page.evaluate(() => {
      document.querySelector('[data-panel="anadir"] [data-cls="Barrel_Red"]').click();
    });
    const vp = await viewportBox(page);
    const wb = await worldBox(page);
    assert(vp && wb, "MP10: faltan cajas del mapa");
    const ptA = worldToClient(wb, 7000, 8000);
    await page.mouse.move(ptA.x, ptA.y);
    await page.mouse.down();
    const draggingAfter = await marker.evaluate((el) => el.classList.contains("dragging"));
    assert(!draggingAfter, "MP10: sustituir el arrastre dejó la previsualización .dragging activa");

    // 2) Esc durante el gesto armado lo cancela: mover no desplaza el mapa y soltar no coloca
    const wbBeforeEsc = await worldBox(page);
    const opsEsc = countOps(page);
    await page.keyboard.press("Escape");
    await page.mouse.move(ptA.x + 80, ptA.y + 40, { steps: 4 });
    await page.mouse.up();
    await sleep(250);
    opsEsc.stop();
    const wbAfterEsc = await worldBox(page);
    assert(opsEsc.n === 0, "MP10(Esc): envió ops tras Esc (" + opsEsc.n + ")");
    assert(
      Math.abs(wbAfterEsc.x - wbBeforeEsc.x) < 1 && Math.abs(wbAfterEsc.y - wbBeforeEsc.y) < 1,
      "MP10(Esc): el mapa se desplazó tras cancelar con Esc"
    );

    // 3) Un pointermove con buttons === 0 cancela el gesto (suelta perdida)
    await page.locator('[data-panel="anadir"] [data-cls="Barrel_Red"]').first().click();
    const wbBeforeLost = await worldBox(page);
    const opsLost = countOps(page);
    await page.evaluate(({ x, y }) => {
      const el = document.querySelector('[data-panel="mapa"] [data-map-viewport="1"]');
      el.dispatchEvent(new PointerEvent("pointerdown", {
        bubbles: true, cancelable: true, pointerId: 20, button: 0, buttons: 1, isPrimary: true,
        clientX: x, clientY: y,
      }));
      window.dispatchEvent(new PointerEvent("pointermove", {
        bubbles: true, cancelable: true, pointerId: 20, button: -1, buttons: 0, isPrimary: true,
        clientX: x + 60, clientY: y + 30,
      }));
      window.dispatchEvent(new PointerEvent("pointerup", {
        bubbles: true, cancelable: true, pointerId: 20, button: 0, buttons: 0, isPrimary: true,
        clientX: x, clientY: y,
      }));
    }, { x: ptA.x, y: ptA.y });
    await sleep(250);
    opsLost.stop();
    const wbAfterLost = await worldBox(page);
    assert(opsLost.n === 0, "MP10(buttons===0): envió ops tras move sin botones");
    assert(
      Math.abs(wbAfterLost.x - wbBeforeLost.x) < 1 && Math.abs(wbAfterLost.y - wbBeforeLost.y) < 1,
      "MP10(buttons===0): el mapa se desplazó tras perder la suelta"
    );

    // 4) store.ts: SSE antes de la respuesta POST del 1er clic normal + 503 en su lectura posterior
    //    + 2º Ctrl+clic (keepArmed=true) no pierde la apertura de Propiedades del 1er clic
    let opsSeq = 0;
    let failNextSceneRead = false;
    await page.route("**/api/scene", async (route) => {
      if (route.request().method() === "GET" && failNextSceneRead) {
        failNextSceneRead = false;
        await route.fulfill({ status: 503, contentType: "application/json", body: '{"ok":false,"code":"temp"}' });
        return;
      }
      await route.continue();
    });
    await page.route("**/api/scene/ops", async (route) => {
      if (route.request().method() === "POST") {
        opsSeq += 1;
        if (opsSeq === 1) {
          const resp = await route.fetch();
          const body = await resp.body();
          // Dejar que el SSE scene.commit entregue rev 2 antes de devolver la respuesta del POST
          await sleep(400);
          failNextSceneRead = true;
          await route.fulfill({ response: resp, body });
          return;
        }
      }
      await route.continue();
    });

    const wbNow = await worldBox(page);
    const p1 = worldToClient(wbNow, 7200, 7400);
    const p2 = worldToClient(wbNow, 7400, 7200);
    // Primer clic normal (keepArmed=false)
    await page.mouse.click(p1.x, p1.y);
    await waitForSnap((s) => s.doc.entities.length === 2, "MP10: primer clic crea entidad");
    // Rearmar mientras el POST #1 sigue retenido y lanzar segundo Ctrl+clic (keepArmed=true)
    await activatePanel(page, "anadir");
    await page.locator('[data-panel="anadir"] [data-cls="Barrel_Red"]').first().click();
    await page.keyboard.down("Control");
    await page.mouse.click(p2.x, p2.y);
    await page.keyboard.up("Control");
    await waitForSnap((s) => s.doc.entities.length === 3, "MP10: segundo clic crea entidad", 10000);

    await page.locator('[data-panel="propiedades"]').first().waitFor({ state: "visible", timeout: 5000 });
  } finally {
    await context.close().catch(() => {});
  }
}

// MP12: a late game-server signal refreshes only unresolved map metadata.
async function MP12(browser) {
  await clearScene();
  let live = false, calls = 0, outage = false;
  let releaseOld;
  const oldGate = new Promise((resolve) => { releaseOld = resolve; });
  const variant = await openStudio(browser, async (page) => {
    await page.route("**/api/status", (route) => route.fulfill({
      status: outage ? 503 : 200, contentType: "application/json",
      body: JSON.stringify({server:live,client:false})
    }));
    await page.route("**/api/map", async (route) => {
      calls += 1;
      if (calls === 1) {
        await oldGate;
        try { await route.fulfill({status:200,contentType:"application/json",body:JSON.stringify({world_size_m:15360,px:4,m_per_px:3840})}); } catch {}
      } else {
        await route.fulfill({status:404,contentType:"application/json",body:JSON.stringify({code:"map_missing",world_size_m:12800})});
      }
    });
  });
  try {
    const page=variant.page;
    await activatePanel(page,"mapa");
    const deadline=Date.now()+5000;
    while(calls<1&&Date.now()<deadline)await sleep(50);
    assert(calls===1,"MP12: missing initial map request");
    live=true;
    await page.locator('[data-testid="luz-servidor"].ok').waitFor({state:"visible",timeout:10000});
    const panel=await waitMapReady(page);
    const grid=panel.locator('[data-map-grid]');
    assert(await grid.getAttribute('viewBox')==='0 0 12800 12800',"MP12: late map extent not resolved before old response");
    assert(calls===2,"MP12: repeated map requests after live connection");
    releaseOld();
    await sleep(2500);
    assert(await grid.getAttribute('viewBox')==='0 0 12800 12800' && await panel.locator('img').count()===0,"MP12: old response overwrote grid or image");
    outage=true;
    await page.locator('[data-testid="luz-servidor"].ok').waitFor({state:"hidden",timeout:8000});
    outage=false;
    await page.locator('[data-testid="luz-servidor"].ok').waitFor({state:"visible",timeout:8000});
    await sleep(2500);
    assert(calls===2 && await grid.getAttribute('viewBox')==='0 0 12800 12800',"MP12: stable authority re-fetched after temporary status outage");
  }finally{releaseOld();await variant.context.close().catch(()=>{});}
}

// MP13/MP14: even a configured image already on screen is provisional until the first live hello.
async function firstHelloImage(browser, imageCase, sameExtent = false) {
  await clearScene();
  let live=false, metaCalls=0, imageCalls=0;
  const oldPng=Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAQAAAAECAIAAAAmkwkpAAAAEElEQVR4nGOQs4mCIwbiOAAhAwtBGUvr+QAAAABJRU5ErkJggg==","base64");
  const newPng=Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAQAAAAECAIAAAAmkwkpAAAAEElEQVR4nGPgz7sDRwzEcQAkIhWRs4hhZgAAAABJRU5ErkJggg==","base64");
  const variant=await openStudio(browser, async(page)=>{
    await page.route("**/api/status",route=>route.fulfill({status:200,contentType:"application/json",body:JSON.stringify({server:live,client:false})}));
    await page.route("**/api/map",route=>{
      metaCalls+=1;
      if(!live) return route.fulfill({status:200,contentType:"application/json",body:JSON.stringify(sameExtent?{world_size_m:12800,px:4}:imageCase?{px:4}:{world_size_m:15360,px:4})});
      return route.fulfill({status:imageCase?200:404,contentType:"application/json",body:JSON.stringify({world_size_m:12800,px:4,code:imageCase?undefined:"map_missing"})});
    });
    await page.route("**/api/map/image*",route=>{
      imageCalls+=1;
      return route.fulfill({status:200,contentType:"image/png",body:live?newPng:oldPng});
    });
  });
  try{
    const page=variant.page;const panel=await waitMapReady(page);
    const pixel=()=>page.evaluate(()=>{const img=document.querySelector('img.map-img');if(!img||!img.complete||!img.naturalWidth)return null;const c=document.createElement('canvas');c.width=c.height=1;const ctx=c.getContext('2d');ctx.drawImage(img,0,0,1,1);return Array.from(ctx.getImageData(0,0,1,1).data).slice(0,3)});
    assert(JSON.stringify(await pixel())==="[30,60,90]","first hello: initial configured image missing");
    assert(metaCalls===1&&imageCalls===1,"first hello: repeated initial requests");
    const beforeBox = sameExtent ? await worldBox(page) : null;
    live=true;
    await page.locator('[data-testid="luz-servidor"].ok').waitFor({state:"visible",timeout:10000});
    if(imageCase){
      const refreshed=await page.waitForFunction(()=>{const img=document.querySelector('img.map-img');if(!img||!img.complete||!img.naturalWidth)return false;const c=document.createElement('canvas');c.width=c.height=1;const ctx=c.getContext('2d');ctx.drawImage(img,0,0,1,1);const p=ctx.getImageData(0,0,1,1).data;return p[0]===15&&p[1]===110&&p[2]===220},null,{timeout:5000}).then(()=>true).catch(()=>false);
      assert(refreshed,"MP14: stale configured image retained after live 200: "+JSON.stringify(await pixel()));
      assert(imageCalls===2,"MP14: expected one live image request");
      if(sameExtent){
        const afterBox=await worldBox(page);
        assert(beforeBox&&afterBox&&["x","y","width","height"].every(k=>Math.abs(beforeBox[k]-afterBox[k])<1),"MP15: same-size first-live image needlessly refitted");
      }
    }else{
      const resolved=await page.waitForFunction(()=>document.querySelector('[data-map-grid]')?.getAttribute('viewBox')==='0 0 12800 12800',null,{timeout:5000}).then(()=>true).catch(()=>false);
      assert(resolved&&await panel.locator('img.map-img').count()===0,"MP13: initial configured image retained after live 404");
      assert(imageCalls===1,"MP13: missing imagery fetched unnecessarily");
    }
    await sleep(2500);assert(metaCalls===2,"first hello: repeated metadata polling");
  }finally{await variant.context.close().catch(()=>{});}
}
async function MP13(browser){await firstHelloImage(browser,false);}
async function MP14(browser){await firstHelloImage(browser,true);}
async function MP15(browser){await firstHelloImage(browser,true,true);}

// MP16: first-live request cannot resolve authority after the status reports lost peer.
async function MP16(browser) {
  await clearScene();
  let live=false, calls=0, releaseSecond;
  const held=new Promise(resolve=>{releaseSecond=resolve});
  const variant=await openStudio(browser,async(page)=>{
    await page.route("**/api/status",route=>route.fulfill({status:200,contentType:"application/json",body:JSON.stringify({server:live,client:false})}));
    await page.route("**/api/map",async route=>{
      const n=++calls;
      if(n===2)await held;
      const size=live?12800:15360;
      await route.fulfill({status:404,contentType:"application/json",body:JSON.stringify({code:"map_missing",world_size_m:size})}).catch(()=>{});
    });
  });
  try{
    const page=variant.page;const panel=await waitMapReady(page);const grid=panel.locator('[data-map-grid]');
    assert(await grid.getAttribute('viewBox')==='0 0 15360 15360'&&calls===1,"MP16: configured initial extent");
    live=true;
    await page.locator('[data-testid="luz-servidor"].ok').waitFor({state:"visible",timeout:10000});
    const deadline=Date.now()+5000;while(calls<2&&Date.now()<deadline)await sleep(50);assert(calls===2,"MP16: no first-live request");
    live=false;
    await page.locator('[data-testid="luz-servidor"].ok').waitFor({state:"hidden",timeout:8000});
    releaseSecond();
    const offlineFallback=await page.waitForFunction(()=>document.querySelector('[data-map-grid]')?.getAttribute('viewBox')==='0 0 15360 15360'&&!!document.querySelector('[data-map-notice=missing]'),null,{timeout:5000}).then(()=>true).catch(()=>false);
    assert(offlineFallback&&calls<=3,'MP16: fallback must remain usable while disconnected');
    const beforeReconnect=calls;
    live=true;
    await page.locator('[data-testid="luz-servidor"].ok').waitFor({state:"visible",timeout:8000});
    const updated=await page.waitForFunction(()=>document.querySelector('[data-map-grid]')?.getAttribute('viewBox')==='0 0 12800 12800',null,{timeout:5000}).then(()=>true).catch(()=>false);
    assert(updated&&calls===beforeReconnect+1,"MP16: lost-peer response falsely resolved live authority; calls="+calls);
  }finally{releaseSecond();await variant.context.close().catch(()=>{});}
}
// MP17: no valid live extent/imagery cannot retain a provisional world size.
async function MP17(browser) {
  await clearScene();let live=false,calls=0;
  const variant=await openStudio(browser,async(page)=>{
    await page.route("**/api/status",route=>route.fulfill({status:200,contentType:"application/json",body:JSON.stringify({server:live,client:false})}));
    await page.route("**/api/map",route=>{calls+=1;return route.fulfill({status:404,contentType:"application/json",body:JSON.stringify(live?{code:"map_missing"}:{code:"map_missing",world_size_m:12800})})});
  });
  try{
    const page=variant.page;const panel=await waitMapReady(page);const grid=panel.locator('[data-map-grid]');
    assert(await grid.getAttribute('viewBox')==='0 0 12800 12800'&&calls===1,"MP17: provisional extent");
    live=true;await page.locator('[data-testid="luz-servidor"].ok').waitFor({state:"visible",timeout:10000});
    const fallback=await page.waitForFunction(()=>document.querySelector('[data-map-grid]')?.getAttribute('viewBox')==='0 0 15360 15360',null,{timeout:5000}).then(()=>true).catch(()=>false);
    assert(fallback&&calls===2,"MP17: missing live extent retained provisional size");
  }finally{await variant.context.close().catch(()=>{});}
}

const RUNNERS = { MP1, MP2, MP3, MP4, MP5, MP6, MP7, MP8, MP9, MP10, MP11, MP12, MP13, MP14, MP15, MP16, MP17 };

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
