import { StreamLanguage } from "@codemirror/language";
import { csharp } from "@codemirror/legacy-modes/mode/clike";

/** C#, shared by the editor and the read-only highlighter so both colour code the same way. */
export const csharpLanguage = StreamLanguage.define(csharp);
