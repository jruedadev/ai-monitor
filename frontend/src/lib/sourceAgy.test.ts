import { describe, expect, it } from "vitest";
import { SOURCE_KEYS, sourceChipLabel, sourceMeta } from "@/lib/sources";

describe("fuente agy (Antigravity CLI)", () => {
  it("tiene identidad visual propia", () => {
    expect(sourceMeta("agy").label).toBe("Antigravity");
    expect(sourceMeta("agy").color).toBe("var(--viz-green)");
  });

  it("aparece en el filtro global de fuente", () => {
    expect(SOURCE_KEYS).toContain("agy");
  });

  it("su chip muestra el nombre de la fuente", () => {
    expect(sourceChipLabel("agy")).toBe("Antigravity");
  });
});
