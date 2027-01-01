/**
 * The largest offer sheet that is accepted. The backend refuses anything larger
 * (MAX_UPLOAD_BYTES in its offers API), so the page and the pass-through route
 * use the same figure and say so before a file is sent.
 */
export const MAX_UPLOAD_BYTES = 5 * 1024 * 1024;
export const MAX_UPLOAD_LABEL = "5 MB";
