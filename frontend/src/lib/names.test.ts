import { describe, expect, it } from "vitest";
import { isBlankName } from "./names";

const BLANKS: [string, string][] = [
  ["U+200B", "​"],
  ["U+FEFF", "﻿"],
  ["U+202E", "‮"],
  ["NUL", "\u0000"],
  ["U+00A0", " "],
  ["U+3000", "　"],
  ["U+2028", " "],
  ["tab", "\t"],
  ["U+3164", "ㅤ"],
  ["U+2800", "⠀"],
  ["U+115F", "ᅟ"],
  ["U+1160", "ᅠ"],
  ["U+FFA0", "ﾠ"],
  ["U+034F", "͏"],
  ["U+FE0F", "️"],
  ["U+180E", "᠎"],
  ["U+00AD", "­"],
  ["combining marks only", "́̂⃝"],
  ["private use", ""],
  ["lone surrogate", "\ud800"],
  ["empty", ""],
  ["plain spaces", "   "],
  ["mix of invisibles", " ​ㅤ⠀\t﻿ "],
];

describe("isBlankName", () => {
  it.each(BLANKS)("treats %s as blank", (_label, s) => {
    expect(isBlankName(s)).toBe(true);
    expect(isBlankName(`  ${s}  `)).toBe(true);
  });

  it("accepts valid names", () => {
    for (const n of ["Jane", "Ja​ne", "Ann Lee", "李雷", "José", "a", "J́"]) {
      expect(isBlankName(n)).toBe(false);
    }
  });

  it("accepts a name with a leading invisible character and letters", () => {
    expect(isBlankName("​Bo")).toBe(false);
  });

  it("is not fooled by non-strings", () => {
    expect(isBlankName(undefined as unknown as string)).toBe(true);
    expect(isBlankName(null as unknown as string)).toBe(true);
  });
});
