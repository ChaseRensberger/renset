import { test } from "bun:test";
import assert from "node:assert/strict";
import { strToU8, zipSync } from "fflate";
import { fonts } from "./src/fonts.js";
import { siteFonts } from "./site-fonts.js";

for (const [archive, layout] of [
  ["Renset", "legacy"],
  ["Renset", "full"],
  ["RensetWeb", "web"],
]) {
  test(`install only web fonts and notices from ${layout} ${archive}.zip`, async () => {
    const notice = layout === "legacy" ? "licenses/icons.txt" : "Licenses/Icons/01.txt";
    const entries = {
      [`${archive}/${notice}`]: strToU8("credits"),
      [`${archive}/static/Other.ttf`]: strToU8("desktop"),
      [`${archive}/../outside.txt`]: strToU8("outside"),
    };
    for (const { family, file } of fonts) {
      if (!family.startsWith("Renset")) continue;
      const group = family.slice(6).replace("MonoNerd", "Mono Nerd");
      const folder = layout === "legacy" ? "web" : layout === "full" ? `${group}/Web` : group;
      entries[`${archive}/${folder}/${file}`] = strToU8("wOF2");
    }
    const zip = zipSync(entries);
    const manifest = strToU8(
      `${Bun.SHA256.hash(zip, "hex")}  ${archive}.zip\n${"0".repeat(64)}  RensetMono.zip`,
    );
    const assets = await siteFonts((name) => {
      if (name === "checksums.txt") return manifest;
      assert.equal(name, `${archive}.zip`);
      return zip;
    });
    assert.equal(assets.size, 21);
    assert.ok(assets.has(notice));
  });
}

test("reject a corrupt web archive without falling back to the full archive", async () => {
  const manifest = strToU8(`${"0".repeat(64)}  Renset.zip\n${"1".repeat(64)}  RensetWeb.zip`);
  await assert.rejects(
    siteFonts((name) => (name === "checksums.txt" ? manifest : new Uint8Array())),
    /Checksum mismatch for RensetWeb.zip/,
  );
});
