import { csharpLanguage } from "./csharp";
import { classHighlighter, highlightTree } from "@lezer/highlight";
import type { ReactNode } from "react";

/** C# source split into lines of highlighted spans, so each line can be its own element. */
export function highlightLines(code: string): ReactNode[][] {
  const lines: ReactNode[][] = [[]];
  let pos = 0;
  const emit = (to: number, cls: string) => {
    if (to <= pos) return;
    const parts = code.slice(pos, to).split("\n");
    parts.forEach((part, i) => {
      if (i > 0) lines.push([]);
      if (part) lines[lines.length - 1].push(cls ? <span key={`${pos}-${i}`} className={cls}>{part}</span> : part);
    });
    pos = to;
  };
  highlightTree(csharpLanguage.parser.parse(code), classHighlighter, (from, to, classes) => {
    emit(from, "");
    emit(to, classes);
  });
  emit(code.length, "");
  return lines;
}
