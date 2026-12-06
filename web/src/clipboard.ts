/** Clipboard helpers with a selectable-text fallback for insecure LAN HTTP. */
export async function copyText(text: string): Promise<boolean> {
  if (!text) return false;
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    /* fall through to manual selection */
  }
  return false;
}

export function selectElement(element: HTMLElement | null | undefined): boolean {
  if (!element) return false;
  try {
    const selection = window.getSelection();
    if (!selection) return false;
    const range = document.createRange();
    range.selectNodeContents(element);
    selection.removeAllRanges();
    selection.addRange(range);
    return true;
  } catch {
    return false;
  }
}

export function isClipboardAvailable(): boolean {
  return typeof navigator !== "undefined" && !!navigator.clipboard?.writeText;
}
