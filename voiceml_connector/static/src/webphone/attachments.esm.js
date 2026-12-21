/**
 * What one picture message can carry. The server checks the same limits, in
 * tools/media.py, and a test there keeps the two equal: the phone asks them
 * before it reads a file, so that a long video never fills the tab's memory
 * only to be refused after its upload.
 */
export const MAX_MEDIA_BYTES = 5000000;
export const MAX_MEDIA_COUNT = 10;

/**
 * The bytes of files (their `size` is known without reading them) or of
 * attachments that are already read.
 *
 * @param {{size: Number}[]} items
 * @returns {Number}
 */
export function mediaBytes(items) {
    return items.reduce((total, {size}) => total + (size || 0), 0);
}

/**
 * Whether `files` can join `attachments` in one message, by size.
 *
 * @param {{size: Number}[]} attachments
 * @param {{size: Number}[]} files
 * @returns {Boolean}
 */
export function mediaFits(attachments, files) {
    return mediaBytes(attachments) + mediaBytes(files) <= MAX_MEDIA_BYTES;
}
