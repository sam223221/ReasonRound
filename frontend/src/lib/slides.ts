import { ApiError, OFFLINE, responseError, UNEXPECTED } from "./api";
import type { UploadedDeck } from "./types";

/** The picture of slide `n` of a deck; the first slide is 1. A deck never changes, so the browser keeps them. */
export const slideUrl = (deck: string, n: number) => `/api/slides/${encodeURIComponent(deck)}/${n}.png`;

const UPLOAD = "/api/teacher/slides";
/** The server's limit (backend/slides.py), checked here first so a large file isn't sent only to be refused. */
export const MAX_SLIDE_BYTES = 60 * 1024 * 1024;
export const TOO_LARGE = "That file is larger than 60 MB.";

export type UploadJob = { done: Promise<UploadedDeck>; abort: () => void };

/**
 * Sends a PDF or PowerPoint file as the raw request body; the server turns it into slide pictures before it
 * answers. XMLHttpRequest rather than fetch because only it reports the upload's progress, which tells
 * "Uploading" (`onProgress`, 0-100) apart from "Converting" (`onSent`: the last byte is out, the server is
 * rendering). The name is URL-encoded: a header carries only Latin-1, and "Uge 5 – interfaces.pdf" has an en dash.
 * `done` rejects with an ApiError, or with an AbortError after `abort()`.
 */
export function uploadSlides(file: File, on: { onProgress: (percent: number) => void; onSent: () => void }): UploadJob {
  const xhr = new XMLHttpRequest();
  const done = new Promise<UploadedDeck>((resolve, reject) => {
    xhr.open("POST", UPLOAD);
    xhr.setRequestHeader("X-Filename", encodeURIComponent(file.name));
    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable && e.total > 0) on.onProgress(Math.floor((e.loaded / e.total) * 100));
    };
    xhr.upload.onload = () => on.onSent();
    xhr.onload = () => {
      if (xhr.status < 200 || xhr.status >= 300) {
        // A proxy in front of the server may refuse a large body with a page of its own, below our 60 MB.
        return reject(responseError(UPLOAD, xhr.status, xhr.responseText, xhr.status === 413 ? "That file is too large for this server." : undefined));
      }
      try {
        resolve(JSON.parse(xhr.responseText) as UploadedDeck);
      } catch {
        reject(new ApiError(xhr.status, UNEXPECTED));
      }
    };
    xhr.onerror = () => reject(new ApiError(0, OFFLINE));
    xhr.onabort = () => reject(new DOMException("The upload was cancelled.", "AbortError"));
    xhr.send(file);
  });
  return { done, abort: () => xhr.abort() };
}
