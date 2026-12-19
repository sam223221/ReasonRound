/* Keyboard shortcuts on the teacher's screens: the presenter's slide keys and D for the live drawing. */

/** Inside a field or the code editor, keys are the text's. */
export const typing = (el: Element) => !!el.closest("input, textarea, select, [contenteditable]:not([contenteditable='false']), .cm-editor");

/** Space on a button or switch presses it, as it should. */
export const pressable = (el: Element) => !!el.closest("button, a[href], summary, [role='switch'], [role='radio'], [role='tab']");
