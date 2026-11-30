/**
 * The canvas is sized in image pixels and scaled by CSS, so the drawing code
 * needs to know how many image pixels a screen pixel is worth (to keep line
 * widths and handle radii constant on screen).
 *
 * The canvas can have no layout at all: it is inside a `hidden` container while
 * the shop page is shown, and a `display: none` element has no width. Dividing
 * by it gives Infinity, and `Infinity || 1` is still Infinity (it is truthy),
 * so the drawing silently stops.
 */
export function fitScale(imageWidth: number, rectWidth: number): number {
  return imageWidth / (rectWidth > 0 ? rectWidth : imageWidth);
}
