import QRCode from "qrcode";
import { useEffect, useState } from "react";

/** A colour token's value ("#0e1310"), so the QR code is drawn in the design's own ink. */
function token(name: string): string {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}

/**
 * A QR code for `url` as a data URL, dark modules in `dark` on `light` (token names).
 * Null while drawing or if drawing failed; the address is always shown next to it as text.
 */
export function useQr(url: string, dark = "--text", light = "--surface"): string | null {
  const [src, setSrc] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    setSrc(null);
    QRCode.toDataURL(url, { margin: 2, width: 560, errorCorrectionLevel: "M", color: { dark: token(dark), light: token(light) } })
      .then((data) => live && setSrc(data))
      .catch(() => live && setSrc(null));
    return () => {
      live = false;
    };
  }, [url, dark, light]);
  return src;
}

/** "aita.sdu.dk" from "https://aita.sdu.dk/?code=ABC123": the address to type when the QR code won't scan. */
export function hostOf(joinUrl: string): string {
  try {
    const u = new URL(joinUrl);
    return u.host + (u.pathname === "/" ? "" : u.pathname);
  } catch {
    return joinUrl;
  }
}
