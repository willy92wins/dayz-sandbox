"use strict";
const assert = require("node:assert/strict");
const { spawn } = require("node:child_process");
const { once } = require("node:events");
const path = require("node:path");
const readline = require("node:readline");
const { chromium } = require("playwright");

const EMPTY = "Preparar lee el juego antes de armar: escena, tu juego, cámara, vestuario, marcas, ambiente y HUD. Solo se arma si todo cuadra.";
const GREEN = ["scene", "in_world", "cam", "marks", "director"];
const prep = (page) => page.locator('[data-panel="preparacion"]');
const postTo = (r, endpoint) => r.request().method() === "POST" && new URL(r.url()).pathname === endpoint;

async function openStudio(browser, url, run, command) {
  const context = await browser.newContext({ locale: "es-ES", baseURL: url, viewport: { width: 1366, height: 800 }, colorScheme: "dark" });
  try {
    const page = await context.newPage();
    page.setDefaultTimeout(7500);
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    await page.goto(url);
    await page.locator("#human-key").fill(process.env.DSBX_HUMAN_KEY);
    await page.getByRole("button", { name: "Entrar" }).click();
    await page.getByText("Conectado", { exact: true }).waitFor();
    await run(page, command);
    assert.deepEqual(errors, [], "Excepciones en la web");
  } finally {
    // Lo interceptado que siga en vuelo ya no prueba nada: sin esto, choca con el reinicio del backend y tumba el guion.
    for (const p of context.pages()) await p.unrouteAll({ behavior: "ignoreErrors" });
    await context.close();
  }
}

// El arnés general usa Backend sin bridge. Esta fixture sirve el mismo dist con
// Backend, Bridge y FakeMod reales del repositorio en puertos efímeros.
async function withFakeMod(browser, run, ...args) {
  const child = spawn("python", ["-B", "-u", path.join(__dirname, "serve_fake_take.py"), ...args], {
    stdio: ["pipe", "pipe", "inherit"], windowsHide: true,
  });
  const closed = once(child, "close");
  const lines = readline.createInterface({ input: child.stdout })[Symbol.asyncIterator]();
  try {
    const { value: port } = await lines.next();
    assert.match(port ?? "", /^\d+$/, "No arrancó la fixture con bridge");
    const command = async (name) => {
      child.stdin.write(name + "\n");
      assert.equal((await lines.next()).value, "ok", "El mod falso no confirmó " + name);
    };
    await openStudio(browser, "http://127.0.0.1:" + port, run, command);
  } finally {
    child.stdin.end();
    const [code] = await closed;
    assert.equal(code, 0, "Terminación de la fixture");
  }
}

async function mode(page, name) {
  await page.getByTestId("barra-superior").getByRole("button", { name: new RegExp("^" + name + "\\b") }).click();
}

async function panel(page, id) {
  const body = page.locator('[data-panel="' + id + '"]');
  if (!await body.isVisible()) await page.locator('.dv-tab[data-tab-panel-id="' + id + '"]').click();
  await body.waitFor();
  return body;
}

async function state(page, label) {
  await prep(page).locator(".panel-header").getByText(new RegExp(" · " + label + "$")).waitFor();
}

async function applyScene(page) {
  const activity = await panel(page, "actividad");
  const [response] = await Promise.all([
    page.waitForResponse((r) => postTo(r, "/api/apply")),
    page.getByTestId("accion-principal").getByRole("button").click(),
  ]);
  assert.equal(response.status(), 200, "Aplicar escena");
  const { op_id } = await response.json();
  await activity.locator('[data-op-id="' + op_id + '"]').getByText("Observado", { exact: true }).waitFor({ timeout: 15000 });
}

async function prepareFromPanel(page, cameraName = "Plano largo") {
  await mode(page, "Rodaje");
  await applyScene(page);
  const takes = await panel(page, "tomas");
  const select = takes.getByRole("combobox");
  await select.selectOption({ label: cameraName });
  const camId = await select.inputValue();
  const [response] = await Promise.all([
    page.waitForResponse((r) => postTo(r, "/api/take/prepare")),
    prep(page).getByRole("button", { name: "Preparar", exact: true }).click(),
  ]);
  assert.equal(response.status(), 200, "Preparar desde Preparación");
  assert.equal(response.request().postDataJSON().cam_id, camId, "Cámara compartida con Tomas");
}

async function openChecks(page) {
  const details = prep(page).locator("details");
  if (!await details.evaluate((el) => el.open)) await details.locator("summary").click();
}

async function checkColor(row, token) {
  const [actual, expected] = await row.evaluate((el, variable) => {
    const marker = document.createElement("span");
    marker.style.color = "var(" + variable + ")";
    el.appendChild(marker);
    const colors = [getComputedStyle(el.querySelector("svg")).color, getComputedStyle(marker).color];
    marker.remove();
    return colors;
  }, token);
  assert.equal(actual, expected, "Color de " + await row.getAttribute("data-check"));
}

async function wardrobe(page, result = "ok") {
  const row = prep(page).locator('[data-check="wardrobe"]');
  await prep(page).locator('[data-check="wardrobe"][data-result="' + result + '"]').waitFor();
  assert.equal(await row.getAttribute("data-result"), result);
  await row.getByText("Vestuario leído", { exact: true }).waitFor();
  if (result === "ok") await row.getByText("El vestuario coincide con el documento", { exact: true }).waitFor();
  if (result === "pending") await row.getByText("Pendiente de lectura de actores", { exact: true }).waitFor();
  if (result === "bad") await row.getByText(/^Vestuario distinto/).waitFor();
  await checkColor(row, result === "ok" ? "--st-obs" : result === "bad" ? "--st-fail" : "--st-pend");
}

async function PR1(browser) {
  await openStudio(browser, process.env.DSBX_URL, async (page) => {
    await mode(page, "Rodaje");
    await prep(page).getByText(EMPTY, { exact: true }).waitFor();
    await state(page, "Lista para preparar");
    assert(await prep(page).getByRole("button", { name: "Preparar" }).isDisabled());
    const preview = await panel(page, "vista-previa");
    await preview.getByText("Elige una cámara.", { exact: true }).waitFor();
  });
}

async function PR2(browser) {
  await withFakeMod(browser, async (page, command) => {
    const properties = await panel(page, "propiedades");
    await properties.locator("#amb-apply").click();
    await properties.getByText("Aplicado y comprobado", { exact: true }).waitFor();
    await command("weather-diff");
    await properties.locator("#amb-apply").click();
    await properties.getByText("Aplicado, pero no coincide: nubes", { exact: true }).waitFor();
    await prepareFromPanel(page);
    await state(page, "Armada");
    await prep(page).getByText("Preparación · Toma 01 · Armada", { exact: true }).waitFor();
    await openChecks(page);
    assert.equal(await prep(page).locator("[data-check]").count(), 7);
    const envRow = prep(page).locator('[data-check="env"][data-result="bad"]');
    assert.equal(await envRow.evaluate((e) => !!e.closest("details")), false);
    await envRow.getByText("Diferencias: nubes", { exact: true }).waitFor();
    await checkColor(envRow, "--st-fail");
    await wardrobe(page, "ok");
    const live = await (await page.request.get("/api/take")).json();
    assert.equal(live.take.state, "armada");
    assert.equal(live.take.cam_id, "cam-04");
    assert.equal(live.checks.env, "bad");
    assert.equal(live.checks.wardrobe, "ok");
  });
}

async function PR3(browser) {
  await withFakeMod(browser, async (page) => {
    await prepareFromPanel(page);
    await state(page, "Armada");
    await openChecks(page);
    const live = await (await page.request.get("/api/take")).json();
    const missing = ["in_world", "checks", "checks_at"].filter((key) =>
      !(key in (key === "in_world" ? live : live.take)));
    assert(!missing.length, "GET /api/take sin campos del contrato: " + missing.join(", "));
    assert.equal(live.in_world, true);
    assert(Number.isInteger(live.take.checks_at));
    for (const id of GREEN) {
      const row = prep(page).locator('[data-check="' + id + '"][data-result="ok"]');
      await row.waitFor();
      await checkColor(row, "--st-obs");
    }
    await prep(page).getByText(/^hace \d+ (s|min|h)$/).waitFor();
    await wardrobe(page, "ok");
    const envRow = prep(page).locator('details [data-check="env"][data-result="ok"]');
    await envRow.waitFor();
    await envRow.getByText("Hora y clima coinciden con el documento", { exact: true }).waitFor();
  });
}

async function PR4(browser) {
  await withFakeMod(browser, async (page, command) => {
    await command("marks-bad");
    await prepareFromPanel(page);
    await state(page, "No se puede armar");
    const failed = prep(page).locator('[data-check="marks"][data-result="bad"]');
    await failed.getByText("Actores en su marca inicial").waitFor();
    assert.equal(await failed.evaluate((e) => !!e.closest("details")), false);
    assert.equal(await prep(page).locator('details [data-check]').count(), 6);
    await prep(page).getByText("Falla 1 de 7 comprobaciones", { exact: true }).waitFor();
    await checkColor(failed, "--st-fail");
    await command("marks-ok");
    const [applied, prepared] = await Promise.all([
      page.waitForResponse((r) => postTo(r, "/api/apply")),
      page.waitForResponse((r) => postTo(r, "/api/take/prepare")),
      failed.getByRole("button", { name: "Reaplicar y preparar" }).click(),
    ]);
    assert.equal(applied.status(), 200);
    assert.equal(prepared.status(), 200);
    await state(page, "Armada");
  });
}

async function testTakeShortcuts(browser) {
  await withFakeMod(browser, async (page) => {
    await applyScene(page);
    const posts = [];
    page.on("request", (r) => {
      if (r.method() === "POST" && new URL(r.url()).pathname.startsWith("/api/take/"))
        posts.push(new URL(r.url()).pathname);
    });
    const clearFocus = () => page.getByTestId("barra-estado").click({ position: { x: 8, y: 8 } });
    await clearFocus();
    for (const key of ["Shift+F9", "Enter", "Escape", "Space"]) await page.keyboard.press(key);
    await mode(page, "Rodaje");
    const cams = await panel(page, "camaras");
    await cams.locator('[data-cam="cam-04"]').click();
    await panel(page, "propiedades");
    const field = page.locator("#f-cam-name");
    await field.focus();
    await page.keyboard.press("Shift+F9");
    await clearFocus();
    await page.evaluate(() => window.dispatchEvent(new KeyboardEvent("keydown", {
      key: "F9", shiftKey: true, repeat: true, bubbles: true, cancelable: true,
    })));
    const takePoll = () => page.waitForRequest((r) => r.method() === "GET" && new URL(r.url()).pathname === "/api/take");
    await takePoll();
    assert.deepEqual(posts, [], "Un atajo actuó en Escena, escribiendo o con repeat");

    await panel(page, "tomas");
    await page.locator("#take-cam").selectOption("cam-04");
    async function keyPost(key, action) {
      await clearFocus();
      const [response] = await Promise.all([
        page.waitForResponse((r) => postTo(r, "/api/take/" + action)), page.keyboard.press(key),
      ]);
      assert.equal(response.status(), 200, key + " → " + action);
      return response.request().postDataJSON();
    }
    assert.equal((await keyPost("Shift+F9", "prepare")).cam_id, "cam-04");
    await panel(page, "preparacion");
    await state(page, "Armada");
    await page.locator("#take-go").focus();
    await page.keyboard.press("Space");
    await panel(page, "propiedades");
    for (const key of ["Enter", "Escape"]) {
      await field.focus();
      await page.keyboard.press(key);
    }
    await takePoll();
    assert.deepEqual(posts, ["/api/take/prepare"], "Intro o Esc actuaron desde un campo");
    await panel(page, "preparacion");
    const preview = await panel(page, "vista-previa");
    let releaseStop;
    const gate = new Promise((resolve) => { releaseStop = resolve; });
    await page.route("**/api/take/stop", async (route) => {
      await gate;
      await route.continue();
    }, { times: 1 });
    const firstStop = keyPost("Escape", "stop");
    try {
      await state(page, "Parando…");
      assert(await preview.getByRole("button", { name: "Previsualizar" }).isDisabled());
    } finally {
      releaseStop();
    }
    const first = (await firstStop).take_id;
    await state(page, "Parada");
    await keyPost("Shift+F9", "prepare");
    await state(page, "Armada");
    await preview.getByRole("button", { name: "Previsualizar" }).click();
    const second = (await keyPost("Enter", "go")).take_id;
    assert.notEqual(first, second);
    await state(page, "Rodando");
    assert(await preview.getByRole("button", { name: "Previsualizar" }).isDisabled());
    assert.equal((await keyPost("Space", "stop")).take_id, second);
    await state(page, "Parada");
    assert.deepEqual(posts, ["prepare", "stop", "prepare", "go", "stop"].map((p) => "/api/take/" + p));
  });
}

async function PR6(browser) {
  await withFakeMod(browser, async (page) => {
    await mode(page, "Rodaje");
    const preview = await panel(page, "vista-previa");
    const effects = [];
    page.on("request", (r) => {
      if (r.method() === "POST" && !r.url().endsWith("/api/profile")) effects.push(new URL(r.url()).pathname);
    });
    const button = (name) => preview.getByRole("button", { name, exact: true });
    for (const [i, t] of [0, 3, 6].entries()) await button(`K${i + 1} a ${t},0 s`).waitFor();
    await preview.getByLabel("Mirek", { exact: true }).getByText("→ M1").waitFor();
    await preview.getByLabel("Linda", { exact: true }).getByText("Quieto").waitFor();
    await preview.getByLabel("Ambiente", { exact: true }).getByText(/06:10.*nubes.*niebla.*lluvia/).waitFor();
    await preview.getByText("No mueve el juego: cámara y actores estimados", { exact: true }).waitFor();
    const slider = preview.getByRole("slider");
    await button("Clave siguiente").click();
    assert.equal(await slider.inputValue(), "3");
    await button("Ir al final").click();
    assert.equal(await slider.inputValue(), "6");
    await preview.getByText("00:06.00", { exact: true }).waitFor();
    await button("Clave anterior").click();
    assert.equal(await slider.inputValue(), "3");
    await button("Ir al principio").click();
    const start = await preview.locator(".preview-cursor").boundingBox();
    await button("Previsualizar").click();
    await page.waitForFunction(() => document.querySelector(".preview-ruler input").valueAsNumber > 0.3);
    await button("Pausar").click();
    const paused = await slider.inputValue();
    assert((await preview.locator(".preview-cursor").boundingBox()).x > start.x);
    await page.waitForRequest((r) => r.url().endsWith("/api/take"));
    assert.equal(await slider.inputValue(), paused);
    assert.deepEqual(effects, [], "El transporte local envió órdenes");
  });
}

async function PR7(browser) {
  await withFakeMod(browser, async (page) => {
    // Quita solo las extensiones del contrato para ejercer el lector legacy incluso tras la integración.
    await page.route("**/api/take", async (route) => {
      const response = await route.fetch();
      const live = await response.json();
      delete live.in_world;
      delete live.checks;
      delete live.checks_motivos;
      delete live.repetibilidad;
      delete live.repeat;
      if (live.take) {
        delete live.take.checks;
        delete live.take.checks_at;
      }
      await route.fulfill({ response, json: live });
    });
    await mode(page, "Rodaje");
    const prepare = prep(page).getByRole("button", { name: "Preparar", exact: true });
    await prepare.click();
    const scene = prep(page).locator('[data-check="scene"][data-result="bad"]');
    await scene.getByRole("button", { name: "Aplicar y preparar" }).click();
    await state(page, "Armada");
    await openChecks(page);
    for (const id of GREEN) {
      await prep(page).locator('[data-check="' + id + '"][data-result="pending"]').getByText("Pendiente").waitFor();
    }
    await wardrobe(page, "pending");
    await prep(page).locator('details [data-check="env"][data-result="pending"]')
      .getByText("Pendiente de lectura de ambiente", { exact: true }).waitFor();
    assert.equal(await prep(page).locator(".prep-summary small").count(), 0, "Fecha inventada en legacy");
  });
}

async function PR8(browser) {
  // Positivo: tres tomas rodadas de verdad, con reset observado entre ellas y desfase medido.
  await withFakeMod(browser, async (page) => {
    await prepareFromPanel(page);
    await state(page, "Armada");
    const takes = await panel(page, "tomas");
    const repeat = takes.locator("#take-repeat");
    const go = takes.locator("#take-go");
    const stop = takes.locator("#take-stop");
    const firstId = (await (await page.request.get("/api/take")).json()).take.take_id;
    const row1 = takes.locator('[data-take-repetibilidad-fila][data-veredicto="PASA"]');
    await row1.first().waitFor();

    for (let n = 1; n <= 3; n++) {
      assert(!(await go.isDisabled()), "PR8: Rodar activo con la toma armada");
      await go.click();
      await state(page, "Rodando");
      assert(!(await stop.isDisabled()), "PR8: Parar activo con la toma rodando");
      await stop.click();
      await state(page, "Parada");
      if (n === 3) break;
      await repeat.waitFor();
      assert(!(await repeat.isDisabled()), "PR8: Repetir toma activo con la toma parada");
      const [prepared] = await Promise.all([
        page.waitForResponse((r) => postTo(r, "/api/take/prepare"), { timeout: 25000 }),
        repeat.click(),
      ]);
      assert.equal(prepared.status(), 200, "PR8: preparar tras repetir " + (n + 1));
      await state(page, "Armada");
      const live = await (await page.request.get("/api/take")).json();
      assert.equal(live.take.state, "armada");
      assert.notEqual(live.take.take_id, firstId, "PR8: la toma repetida cambia de id");
      assert.equal(live.repetibilidad.tomas.length, n + 1);
      await takes.locator('[data-take-repetibilidad-fila][data-veredicto="PASA"]').nth(n).waitFor();
    }
    const conj = takes.locator("[data-take-repetibilidad-conjunto]");
    await takes.locator('[data-take-repetibilidad-conjunto][data-veredicto="PASA"]').waitFor({ timeout: 15000 });
    assert.equal(await takes.locator("[data-take-repetibilidad-fila]").count(), 3);
    assert.equal(await takes.locator('[data-take-repetibilidad-fila][data-veredicto="PASA"]').count(), 3);
    assert.equal(await conj.getAttribute("data-veredicto"), "PASA");
    await conj.getByText("Veredicto conjunto: PASA (3 tomas)", { exact: true }).waitFor();
  });

  // P1-6: repeat en falla por doc_changed con el documento activo ya editado y aplicado.
  await withFakeMod(browser, async (page) => {
    await prepareFromPanel(page);
    await state(page, "Armada");
    let takes = await panel(page, "tomas");
    const oldId = (await (await page.request.get("/api/take")).json()).take.take_id;
    await takes.locator("#take-stop").click();
    await state(page, "Parada");
    const scene = await page.evaluate(async () =>
      (await fetch("/api/scene", { credentials: "same-origin" })).json());
    const edited = await page.request.post("/api/scene/ops", {
      headers: { Authorization: "Bearer " + process.env.DSBX_HUMAN_KEY },
      data: {
        doc_id: scene.doc_id, request_id: "pr8-doc-change", base_rev: scene.rev, label: null,
        ops: [{ name: "camera.set", target: "cam-04", args: { name: "Plano largo B" } }],
      },
    });
    assert.equal(edited.status(), 200, "PR8 P1-6: editar documento");
    const ed = await edited.json();
    assert(ed.ok, "PR8 P1-6: editar documento " + JSON.stringify(ed));
    await takes.locator("#take-cam option", { hasText: "Plano largo B" }).waitFor({ state: "attached" });
    await applyScene(page);
    takes = await panel(page, "tomas");
    const repeat = takes.locator("#take-repeat");
    let forceFalla = false;
    await page.route("**/api/take/repeat", async (route) => {
      await route.fulfill({
        status: 200, contentType: "application/json",
        body: JSON.stringify({ ok: true, op_id: "op-forzada", state: "reseteando" }),
      });
    });
    await page.route("**/api/take", async (route) => {
      if (route.request().method() !== "GET") return route.continue();
      const response = await route.fetch();
      const live = await response.json();
      if (forceFalla) {
        live.repeat = {
          estado: "falla", veredicto: "INCONCLUSO", motivo: "doc_changed",
          motivos: [{ tipo: "doc_changed", detalle: "doc_changed" }],
        };
      }
      await route.fulfill({ response, json: live });
    });
    const prepares = [];
    page.on("request", (r) => {
      if (r.method() === "POST" && new URL(r.url()).pathname === "/api/take/prepare") prepares.push(r.url());
    });
    forceFalla = true;
    await repeat.click();
    await page.waitForTimeout(1000);
    assert.equal(prepares.length, 0, "PR8 P1-6: se llamó a prepare tras repeat en falla: " + prepares.join(", "));
    await takes.locator("[data-take-estado]")
      .getByText(/documento cambió durante la repetición/i).waitFor();
    assert(!(await repeat.isDisabled()), "PR8 P1-6: repeatingTake quedó activo");
    const live = await page.evaluate(async () =>
      (await fetch("/api/take", { credentials: "same-origin" })).json());
    assert.equal(live.take.state, "parada", "PR8 P1-6: quedó toma armada nueva");
    assert.equal(live.take.take_id, oldId, "PR8 P1-6: cambió la toma activa");
  });

  // Negativo P1-1: tres Preparar+Parar sin Rodar no pueden dar PASA.
  await withFakeMod(browser, async (page) => {
    await prepareFromPanel(page);
    await state(page, "Armada");
    const takes = await panel(page, "tomas");
    const repeat = takes.locator("#take-repeat");
    const stop = takes.locator("#take-stop");
    for (let n = 2; n <= 3; n++) {
      await stop.click();
      await state(page, "Parada");
      await repeat.waitFor();
      assert(!(await repeat.isDisabled()), "PR8(-): Repetir toma activo con la toma parada");
      const [prepared] = await Promise.all([
        page.waitForResponse((r) => postTo(r, "/api/take/prepare"), { timeout: 25000 }),
        repeat.click(),
      ]);
      assert.equal(prepared.status(), 200, "PR8(-): preparar tras repetir " + n);
      await state(page, "Armada");
    }
    await stop.click();
    await state(page, "Parada");
    await takes.locator("[data-take-repetibilidad-fila]").nth(2).waitFor();
    assert.equal(await takes.locator("[data-take-repetibilidad-fila]").count(), 3);
    const conj = takes.locator("[data-take-repetibilidad-conjunto]");
    assert.notEqual(await conj.getAttribute("data-veredicto"), "PASA",
      "PR8(-): tres Preparar+Parar sin Rodar dan PASA");
    await conj.getByText(/Veredicto conjunto: INCONCLUSO/).waitFor();
  });
}

async function PR9(browser) {
  // P2: antes de la primera toma ya hay lectura de ambiente y la fila se pinta.
  await withFakeMod(browser, async (page) => {
    const properties = await panel(page, "propiedades");
    await properties.locator("#amb-apply").click();
    await properties.getByText("Aplicado y comprobado", { exact: true }).waitFor();
    await mode(page, "Rodaje");
    const live = await (await page.request.get("/api/take")).json();
    assert.equal(live.take, null, "PR9: no debe haber toma");
    assert.equal(live.checks.env, "ok", "PR9: lectura de ambiente " + JSON.stringify(live.checks));
    await prep(page).getByText(EMPTY, { exact: true }).waitFor({ state: "detached" });
    await openChecks(page);
    const envRow = prep(page).locator('details [data-check="env"][data-result="ok"]');
    await envRow.waitFor();
    await envRow.getByText("Hora y clima coinciden con el documento", { exact: true }).waitFor();
  });
}

async function PR10(browser) {
  // P1: el 'listo' del repeat de otra revision no dispara el prepare automatico.
  await withFakeMod(browser, async (page) => {
    await prepareFromPanel(page);
    await state(page, "Armada");
    let takes = await panel(page, "tomas");
    await takes.locator("#take-stop").click();
    await state(page, "Parada");
    const scene = await page.evaluate(async () =>
      (await fetch("/api/scene", { credentials: "same-origin" })).json());
    await page.route("**/api/take/repeat", async (route) => {
      await route.fulfill({
        status: 200, contentType: "application/json",
        body: JSON.stringify({ ok: true, op_id: "op-forzada", state: "reseteando",
          doc_id: scene.doc_id, rev: scene.rev, hash: scene.hash }),
      });
    });
    await page.route("**/api/take", async (route) => {
      if (route.request().method() !== "GET") return route.continue();
      const response = await route.fetch();
      const live = await response.json();
      live.repeat = {
        estado: "listo", veredicto: "PASA", motivos: [],
        doc_id: scene.doc_id, rev: scene.rev - 1, hash: scene.hash,
      };
      await route.fulfill({ response, json: live });
    });
    const prepares = [];
    page.on("request", (r) => {
      if (r.method() === "POST" && new URL(r.url()).pathname === "/api/take/prepare") prepares.push(r.url());
    });
    await takes.locator("#take-repeat").click();
    await page.waitForTimeout(1000);
    assert.equal(prepares.length, 0, "PR10: se llamó a prepare con repeat de otra revisión");
    await takes.locator("[data-take-estado]")
      .getByText(/documento cambió durante la repetición/i).waitFor();
    assert(!(await takes.locator("#take-repeat").isDisabled()), "PR10: repeatingTake quedó activo");
    // P1: el fallo de repeatTake (code 'checks') tampoco hereda las comprobaciones de la toma.
    await panel(page, "preparacion");
    await state(page, "No se puede armar");
    await openChecks(page);
    await prep(page).locator('[data-check="cam"][data-result="pending"]').waitFor();
    assert.equal(await prep(page).locator('[data-check="cam"][data-result="ok"]').count(), 0,
      "PR10: el rechazo hereda la cámara ok de la toma anterior");
    assert.equal(await prep(page).locator('[data-result="ok"]').count(), 1,
      "PR10: solo tu juego conectado");
  });
}

async function PR11(browser) {
  // P1: tras un prepare rechazado no se heredan las comprobaciones de la toma anterior.
  await withFakeMod(browser, async (page) => {
    await prepareFromPanel(page);
    await state(page, "Armada");
    await openChecks(page);
    for (const id of ["scene", "cam", "marks", "director"]) {
      await prep(page).locator('[data-check="' + id + '"][data-result="ok"]').waitFor();
    }
    await wardrobe(page, "ok");
    const takes = await panel(page, "tomas");
    await takes.locator("#take-stop").click();
    await state(page, "Parada");
    // El servidor rechaza el siguiente prepare sin crear toma: la toma vieja sigue en /api/take.
    await page.route("**/api/take/prepare", async (route) => {
      if (route.request().method() !== "POST") return route.continue();
      await route.fulfill({
        status: 409, contentType: "application/json",
        body: JSON.stringify({ ok: false, code: "no_director", pointer: "", msg: "Tu juego no está conectado" }),
      });
    });
    await prep(page).getByRole("button", { name: "Preparar", exact: true }).click();
    await prep(page).getByText("Tu juego no está conectado", { exact: true }).waitFor();
    await state(page, "No se puede armar");
    const live = await (await page.request.get("/api/take")).json();
    assert.equal(live.take.state, "parada", "PR11: la toma vieja sigue en el servidor");
    assert.equal(live.checks.cam, "ok", "PR11: el servidor sigue sirviendo las lecturas viejas");
    await openChecks(page);
    for (const id of ["scene", "cam", "marks", "director"]) {
      const row = prep(page).locator('[data-check="' + id + '"][data-result="pending"]');
      await row.waitFor();
      await row.getByText("Pendiente", { exact: true }).waitFor();
    }
    await wardrobe(page, "pending");
    await prep(page).locator('details [data-check="env"][data-result="pending"]')
      .getByText("Pendiente de lectura de ambiente", { exact: true }).waitFor();
    assert.equal(await prep(page).locator('[data-result="ok"]').count(), 1, "PR11: solo tu juego conectado");
    assert.equal(await prep(page).locator('[data-result="bad"]').count(), 0, "PR11: sin bad heredados");
  });
}

async function PR12(browser) {
  // P1: un prepare rechazado por repetibilidad (code 'checks') no hereda las comprobaciones.
  await withFakeMod(browser, async (page) => {
    await prepareFromPanel(page);
    await state(page, "Armada");
    await openChecks(page);
    for (const id of ["scene", "cam", "marks", "director"]) {
      await prep(page).locator('[data-check="' + id + '"][data-result="ok"]').waitFor();
    }
    await wardrobe(page, "ok");
    const takes = await panel(page, "tomas");
    await takes.locator("#take-stop").click();
    await state(page, "Parada");
    // El servidor rechaza el siguiente prepare por repetibilidad con el codigo 'checks'.
    await page.route("**/api/take/prepare", async (route) => {
      if (route.request().method() !== "POST") return route.continue();
      await route.fulfill({
        status: 409, contentType: "application/json",
        body: JSON.stringify({ ok: false, code: "checks", pointer: "",
          msg: "La escena no vuelve igual: act-01: vestuario" }),
      });
    });
    await prep(page).getByRole("button", { name: "Preparar", exact: true }).click();
    await prep(page).getByText("La escena no vuelve igual: act-01: vestuario", { exact: true }).waitFor();
    await state(page, "No se puede armar");
    const live = await (await page.request.get("/api/take")).json();
    assert.equal(live.take.state, "parada", "PR12: la toma vieja sigue en el servidor");
    assert.equal(live.checks.cam, "ok", "PR12: el servidor sigue sirviendo las lecturas viejas");
    await openChecks(page);
    for (const id of ["scene", "cam", "marks", "director"]) {
      const row = prep(page).locator('[data-check="' + id + '"][data-result="pending"]');
      await row.waitFor();
      await row.getByText("Pendiente", { exact: true }).waitFor();
    }
    await wardrobe(page, "pending");
    await prep(page).locator('details [data-check="env"][data-result="pending"]')
      .getByText("Pendiente de lectura de ambiente", { exact: true }).waitFor();
    assert.equal(await prep(page).locator('[data-result="ok"]').count(), 1, "PR12: solo tu juego conectado");
    assert.equal(await prep(page).locator('[data-result="bad"]').count(), 0, "PR12: sin bad heredados");
    await prep(page).getByText("La escena no vuelve igual: act-01: vestuario", { exact: true }).waitFor();
  });
}

async function PR13(browser) {
  // P2-4: si la camara de la toma ya no esta en el documento, no se puede repetir.
  await withFakeMod(browser, async (page) => {
    await prepareFromPanel(page);
    await state(page, "Armada");
    const takes = await panel(page, "tomas");
    const repeat = takes.locator("#take-repeat");
    const repeats = [];
    page.on("request", (r) => {
      if (r.method() === "POST" && new URL(r.url()).pathname === "/api/take/repeat") repeats.push(r.url());
    });
    await takes.locator("#take-stop").click();
    await state(page, "Parada");
    assert(!(await repeat.isDisabled()), "PR13: Repetir activo con la toma parada");
    const camId = await takes.locator("#take-cam").inputValue();
    const scene = await page.evaluate(async () =>
      (await fetch("/api/scene", { credentials: "same-origin" })).json());
    const edited = await page.request.post("/api/scene/ops", {
      headers: { Authorization: "Bearer " + process.env.DSBX_HUMAN_KEY },
      data: {
        doc_id: scene.doc_id, request_id: "pr13-cam-delete", base_rev: scene.rev, label: null,
        ops: [{ name: "camera.delete", target: camId, args: {} }],
      },
    });
    assert.equal(edited.status(), 200, "PR13: borrar camara");
    const ed = await edited.json();
    assert(ed.ok, "PR13: borrar camara " + JSON.stringify(ed));
    await takes.locator('#take-cam option[value="' + camId + '"]').waitFor({ state: "detached" });
    assert(await repeat.isDisabled(), "PR13: Repetir activo con la camara de la toma borrada");
    assert.equal(await repeat.getAttribute("title"), "La cámara de esta toma ya no está en el documento");
    await repeat.evaluate((el) => el.click());
    await page.waitForTimeout(300);
    assert.equal(repeats.length, 0, "PR13: se mando repeat con la camara borrada");
    const live = await (await page.request.get("/api/take")).json();
    assert.equal(live.take.state, "parada", "PR13: la toma vieja sigue parada");
  });
}

async function PR14(browser) {
  // La guía de la primera toma, con la escena del lanzador: de aplicar a toma hecha con un solo botón.
  await withFakeMod(browser, async (page) => {
    const guide = page.locator(".guide-bar");
    const step = (n) => page.locator('.guide-bar[data-guide-step="' + n + '"]').waitFor({ timeout: 20000 });
    const act = page.locator("#guide-action");
    const shot = async (name) => {
      if (process.env.DSBX_SHOT_DIR) await page.screenshot({ path: path.join(process.env.DSBX_SHOT_DIR, "guia-" + name + ".png") });
    };
    let reads = 0;
    await page.route("**/api/take", async (route) => {
      const response = await route.fetch();
      await route.fulfill({ response, json: { ...(await response.json()), in_world: false } });
      reads += 1;
    });
    // La página ya leyó el estado de verdad al abrirse: hasta la segunda lectura simulada no cuenta.
    while (reads < 2) await page.waitForTimeout(50);
    await step(1);
    assert.equal(await act.count(), 0, "PR14(-): sin juego no hay nada que pulsar");
    await shot("1");
    await page.unroute("**/api/take");
    await step(2);
    await shot("2");
    await act.getByText("Aplicar y preparar", { exact: true }).waitFor();
    await act.click();
    await step(3);
    await act.getByText("Rodar", { exact: true }).waitFor();
    await state(page, "Armada");
    await shot("3");
    await act.click();
    await guide.getByText(/^Rodando: mira la ventana del juego/).waitFor();
    assert.equal(await act.count(), 0, "PR14(-): botón mientras rueda");
    await step(4);
    await act.getByText("Repetir toma", { exact: true }).waitFor();
    await shot("4");
    // Si la escena cambia, la guía vuelve a ofrecer prepararla.
    const scene = await page.evaluate(async () => (await fetch("/api/scene", { credentials: "same-origin" })).json());
    const edited = await page.request.post("/api/scene/ops", {
      headers: { Authorization: "Bearer " + process.env.DSBX_HUMAN_KEY },
      data: { doc_id: scene.doc_id, request_id: "pr14-hora", base_rev: scene.rev, label: null,
        ops: [{ name: "entity.move", target: "obj-04", args: { x: 6195, z: 7638 } }] },
    });
    assert.equal(edited.status(), 200, "PR14: mover un bidón " + await edited.text());
    await step(2);
    await act.getByText("Aplicar y preparar", { exact: true }).waitFor();
    await page.locator("#guide-close").click();
    await guide.waitFor({ state: "detached" });
    await page.reload();
    await page.getByText("Conectado", { exact: true }).waitFor();
    assert.equal(await guide.count(), 0, "PR14(-): vuelve a salir tras cerrarla");
    await page.getByTestId("barra-superior").getByRole("button", { name: /^Herramientas/ }).click();
    await page.getByRole("menuitem", { name: "Guía: tu primera toma" }).click();
    await guide.waitFor();
  }, "primera-escena");
}

async function PR15(browser) {
  // Con una escena propia la guía no sale sola.
  await withFakeMod(browser, async (page) => {
    await page.locator('[data-panel="jerarquia"] [data-entity-id]').first().waitFor();
    assert.equal(await page.locator(".guide-bar").count(), 0);
  });
}

async function PR16(browser) {
  // Al cargar el mundo se pierde la conexión un momento: la guía vuelve a preparar sola, una sola vez.
  await withFakeMod(browser, async (page) => {
    let applies = 0;
    page.on("request", (r) => { if (r.method() === "POST" && new URL(r.url()).pathname === "/api/apply") applies += 1; });
    await page.route("**/api/take", async (route) => {
      const response = await route.fetch();
      const data = await response.json();
      if (data.take?.state === "armada") data.take = { ...data.take, state: "fallida", reason: "conexion_perdida" };
      await route.fulfill({ response, json: data });
    });
    const act = page.locator("#guide-action");
    await act.click();
    for (let i = 0; i < 200 && applies < 2; i++) await page.waitForTimeout(100);
    assert.equal(applies, 2, "PR16: no reintenta sola");
    await page.waitForTimeout(6000);
    assert.equal(applies, 2, "PR16(-): reintenta sin parar");
    await act.getByText("Aplicar y preparar", { exact: true }).waitFor();
  }, "primera-escena");
}

module.exports = { testTakeShortcuts };

async function main() {
  const rows = { PR1, PR2, PR3, PR4, PR5: testTakeShortcuts, PR6, PR7, PR8, PR9, PR10, PR11, PR12, PR13, PR14, PR15, PR16 };
  const selected = process.env.DSBX_ONLY?.toUpperCase().split(",").map((s) => s.trim()) ?? Object.keys(rows);
  const browser = await chromium.launch({ headless: true });
  const failed = [];
  try {
    for (const id of selected) {
      try {
        await rows[id](browser);
        console.log(id + " OK");
      } catch (e) {
        failed.push(id);
        console.error(id + " FALLA: " + e.message);
      }
    }
  } finally {
    await browser.close();
  }
  if (failed.length) throw new Error("Filas fallidas: " + failed.join(", "));
  console.log("PREPARACION E2E OK (" + selected.join(",") + ")");
}

if (require.main === module) main().catch((e) => { console.error(e.message); process.exitCode = 1; });
