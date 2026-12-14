/** The pipeline's row tints as SVG — shared by the row screen and the
 *  transcript review's image pane.
 *
 *  The tints are not computed here: the drafts payload carries `RowTint`
 *  records (a colour and the rectangles it fills), and a row is painted as one
 *  path with the record's fill and alpha. */

/** One row's tint as an SVG path: its rectangles as subpaths, filled once at
 *  the record's alpha — the pipeline's single composite. */
export function tintPath(rects) {
  return (rects || []).map((r) => `M${r.x0} ${r.y0}H${r.x1}V${r.y1}H${r.x0}Z`).join("");
}

/** The tints → the row layer's paths. The fill and the opacity come from the
 *  record, never from a colour rule here. */
export function paintTints(group, tints) {
  group.replaceChildren(
    ...(tints || []).map((tint) => {
      const [red, green, blue, alpha] = tint.colour;
      const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
      path.setAttribute("d", tintPath(tint.rects));
      path.setAttribute("fill", `rgb(${red} ${green} ${blue})`);
      path.setAttribute("fill-opacity", String(alpha / 255));
      return path;
    }),
  );
}
