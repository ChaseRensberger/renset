import { test } from "bun:test";
import { readFileSync } from "node:fs";
import { chromium } from "playwright-core";
import { createServer } from "vite";
import assert from "node:assert/strict";

test("Renset single-page specimen, downloads, typography and reading", async () => {
  await import("./ensure-fonts.js");
  const server = await createServer({
    cacheDir: "node_modules/.vite-test",
    server: { host: "127.0.0.1", port: 0 },
  });
  await server.listen();
  const browser = await chromium.launch({
    executablePath: process.env.CHROME || "/usr/bin/chromium",
  });
  try {
    const page = await browser.newPage();
    page.setDefaultTimeout(10000);
    let tag = null;
    let assets;
    await page.route(
      "https://api.github.com/repos/ChaseRensberger/renset/releases/latest",
      (route) => route.fulfill(tag ? { json: { tag_name: tag, assets } } : { status: 404 }),
    );
    const errors = [];
    page.on("pageerror", (error) => errors.push(error.message));
    await page.goto(server.resolvedUrls.local[0]);
    const click = (name) => page.getByRole("button", { name, exact: true }).click();
    await page
      .getByRole("region", { name: "Type specimen" })
      .getByRole("button", { name: "Sans" })
      .click();
    assert.equal(await page.locator("h1 text").getAttribute("font-family"), "RensetSans");
    assert.equal(
      await page.locator('link[rel="preload"][as="font"][crossorigin]').getAttribute("href"),
      "/fonts/RensetMono-Regular.woff2",
    );
    assert.ok(
      await page.evaluate(() => [...document.fonts].every((face) => face.display === "swap")),
    );
    for (const selector of ["body", "header a", "a[download]", "footer a"]) {
      assert.match(
        await page
          .locator(selector)
          .first()
          .evaluate((el) => getComputedStyle(el).fontFamily),
        /^RensetMono,/,
      );
    }
    assert.equal(await page.getByText("Compare").count(), 0);
    assert.equal(await page.getByText("FAQ").count(), 0);
    assert.equal(
      await page.getByRole("link", { name: "Latest release" }).getAttribute("href"),
      "https://github.com/ChaseRensberger/renset/releases/latest",
    );
    const [download] = await Promise.all([
      page.waitForEvent("download"),
      page.getByRole("link", { name: "Download Renset" }).click(),
    ]);
    assert.equal(download.suggestedFilename(), "Renset.zip");
    assert.equal(await download.failure(), null);
    const options = page.getByRole("button", { name: "More download options" });
    for (const family of ["Sans", "Serif"]) {
      await options.click();
      const [partial] = await Promise.all([
        page.waitForEvent("download"),
        page.getByRole("menuitem", { name: family, exact: true }).click(),
      ]);
      assert.equal(partial.suggestedFilename(), `Renset${family}.zip`);
      assert.equal(await partial.failure(), null);
    }
    const tester = page.getByLabel("Try Renset");
    await tester.fill("Renset 0123");
    await click("Italic");
    await page.getByRole("slider", { name: "Weight" }).press("End");
    assert.equal(await tester.evaluate((el) => getComputedStyle(el).fontWeight), "900");
    assert.equal(await tester.evaluate((el) => getComputedStyle(el).fontStyle), "italic");
    await click("Reset tester");
    await page
      .getByRole("region", { name: "Sandbox" })
      .getByRole("button", { name: "Nerd" })
      .click();
    assert.ok((await tester.inputValue()).includes("\uf126"));
    await page.getByRole("slider", { name: "Weight" }).press("End");
    assert.equal(await tester.evaluate((el) => getComputedStyle(el).fontWeight), "700");
    await click("Icons");
    assert.ok(await page.getByText("U+F07B").isVisible());
    await click("Numbers");
    await click("7");
    assert.ok(await page.getByText("U+0037").isVisible());
    assert.match(await page.locator("article").textContent(), /^Lorem ipsum/);
    const references = [];
    for (const family of ["Sans", "Serif"]) {
      const [name, axes] = family === "Sans" ? ["Figtree", "wght"] : ["SourceSerif4", "opsz,wght"];
      for (const style of ["normal", "italic"]) {
        const path = `sources/${name}${style === "italic" ? "-Italic" : ""}[${axes}].ttf`;
        references.push({ family, style, data: readFileSync(path).toString("base64") });
      }
    }
    await page.evaluate(async (references) => {
      for (const { family, style, data } of references)
        document.fonts.add(
          new FontFace(`Base${family}`, `url(data:font/ttf;base64,${data})`, {
            weight: "300 900",
            style,
          }),
        );
      await Promise.all([...document.fonts].map((face) => face.load()));
    }, references);
    assert.equal(
      await page.evaluate(
        () => [...document.fonts].filter((f) => f.family.startsWith("Renset")).length,
      ),
      20,
    );
    assert.ok(
      await page.evaluate(() => {
        const ctx = document.createElement("canvas").getContext("2d");
        return ["RensetMono", "RensetMonoNerd"].every((name) => {
          const symbols = "giW0→←⇒—․‥…⋮⋯⋰⋱∞⟵⟶⟷" + (name.endsWith("Nerd") ? "\uf126\ue0b0" : "");
          for (const weight of [400, 500, 600, 700]) {
            for (const style of ["normal", "italic"]) {
              ctx.font = `${style} ${weight} 100px ${name}`;
              for (const text of [...symbols, "a->b != c => d"])
                if (Math.abs(ctx.measureText(text).width - 60 * text.length) >= 0.1) return false;
            }
          }
          return true;
        });
      }),
    );
    const proportions = await page.evaluate(() => {
      const ctx = document.createElement("canvas").getContext("2d");
      const widths = [];
      for (const family of ["Sans", "Serif"]) {
        for (const style of ["normal", "italic"]) {
          for (const weight of [300, 400, 700, 900]) {
            for (const size of [20, 64]) {
              const measure = (source) => {
                ctx.font = `${style} ${weight} ${size}px ${source}${family}`;
                return ctx.measureText("The movement of human attention").width;
              };
              widths.push({
                family,
                size,
                style,
                weight,
                ratio: measure("Renset") / measure("Base"),
              });
            }
          }
        }
      }
      return widths;
    });
    for (const sample of proportions) {
      const display = sample.family === "Serif" && sample.size === 64;
      const [min, max] = display ? [1.09, 1.16] : [1.04, 1.08];
      assert.ok(sample.ratio > min && sample.ratio < max, JSON.stringify(sample));
    }
    const pdf = await page.pdf({ format: "A4" });
    assert.ok(pdf.includes("RensetSerif") && pdf.includes("RensetSans"));
    await page.locator("#reading").getByRole("button", { name: "Sans" }).click();
    await page.getByRole("slider", { name: "Reading size" }).press("End");
    await page.getByRole("slider", { name: "Line height" }).press("End");
    assert.equal(
      await page.locator("article").evaluate((el) => getComputedStyle(el).lineHeight),
      "56px",
    );
    assert.equal(
      await page.locator("article").evaluate((el) => getComputedStyle(el).fontFamily),
      "RensetSans",
    );
    const scheme = () =>
      page.evaluate(() => getComputedStyle(document.documentElement).colorScheme);
    await page.emulateMedia({ colorScheme: "dark" });
    assert.equal(await scheme(), "dark");
    await page.evaluate(() => localStorage.setItem("renset.mode", "light"));
    for (tag of ["v0.1.0", "v0.1.1"]) {
      await page.reload();
      const releases = "https://github.com/ChaseRensberger/renset/releases";
      assert.equal(
        await page.getByRole("link", { name: tag }).getAttribute("href"),
        `${releases}/tag/${tag}`,
      );
      assert.deepEqual(
        await page.locator("a[download]").evaluateAll((links) => links.map((link) => link.href)),
        [`${releases}/download/${tag}/Renset.zip`],
      );
    }
    tag = "v0.1.7";
    assets = [
      { name: "Renset.zip", size: 29581512 },
      { name: "RensetMono.zip", size: 3942948, digest: `sha256:${"a".repeat(64)}` },
    ];
    await page.reload();
    await page.getByRole("link", { name: tag }).waitFor();
    await options.click();
    await page.getByRole("menu").waitFor();
    assert.equal(await page.getByRole("menuitem").count(), 3);
    assert.equal(
      await page.getByRole("menuitem", { name: "Mono, 3.9 MB" }).getAttribute("href"),
      "https://github.com/ChaseRensberger/renset/releases/download/v0.1.7/RensetMono.zip",
    );
    await page.getByRole("menuitem", { name: "Terminal download" }).click();
    const dialog = page.getByRole("dialog");
    await dialog.getByLabel("Package").selectOption("RensetMono.zip");
    const url = "https://github.com/ChaseRensberger/renset/releases/download/v0.1.7/RensetMono.zip";
    assert.equal(
      await dialog.getByRole("tabpanel").locator("code").textContent(),
      `curl -fLO ${url}`,
    );
    await dialog.getByRole("tab", { name: "wget" }).click();
    await page.context().grantPermissions(["clipboard-write", "clipboard-read"]);
    await dialog
      .getByRole("tabpanel", { name: "wget" })
      .getByRole("button", { name: "Copy download command" })
      .click();
    assert.equal(await page.evaluate(() => navigator.clipboard.readText()), `wget ${url}`);
    await dialog.getByRole("button", { name: "Copy verification command" }).click();
    assert.equal(
      await page.evaluate(() => navigator.clipboard.readText()),
      `echo '${"a".repeat(64)}  RensetMono.zip' | if command -v sha256sum >/dev/null; then sha256sum -c -; else shasum -a 256 -c -; fi`,
    );
    await page.keyboard.press("Escape");
    await dialog.waitFor({ state: "hidden" });
    assert.equal(await scheme(), "dark");
    assert.equal(
      await page.getByRole("link", { name: "GitHub" }).getAttribute("href"),
      "https://github.com/ChaseRensberger/renset",
    );
    assert.equal(await page.locator('a[href="https://rensberger.xyz/"]').count(), 2);
    assert.equal(
      await page
        .getByRole("contentinfo")
        .getByRole("link", { name: "License" })
        .getAttribute("href"),
      "https://github.com/ChaseRensberger/renset/blob/main/LICENSE",
    );
    for (const mode of ["light", "dark"]) {
      await page.emulateMedia({ colorScheme: mode });
      assert.equal(await scheme(), mode);
      for (const width of [320, 390, 768, 1024, 1440]) {
        await page.setViewportSize({ width, height: 820 });
        assert.equal(
          await page.evaluate(() => document.body.scrollWidth),
          width,
          `${mode} at ${width}`,
        );
      }
    }
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
    await server.close();
  }
}, 600000);
