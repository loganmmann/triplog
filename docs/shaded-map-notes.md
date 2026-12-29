# Shaded map notes

These notes cover the click-in, outline, and sheet changes to the shaded city map in `web-shaded/`: what was decided, and why. The code is in `web-shaded/js/app.js` and `web-shaded/shaded.css`.

## Click-in zoom

The click-in zoom is where the camera flies when you click a city or pick it in the **Change city** search. The city's shading is gone at that zoom, and the title switches from "Japan" to the city name.

Each city's click-in zoom starts from a fit of the city's mainland boundary into the map area above the sheet. Two constants then add zoom levels on top of the fit:

- `CLICK_IN_ZOOM_IN` adds the same amount to every city. It is 0.75.
- `CITY_CLICK_IN_EXTRA` adds more for one city. It holds `{kyoto: 1.25}`.

The click-in zoom is still at least `MIN_CLICK_IN` (0.5) above the overview.

There are three options for `CLICK_IN_ZOOM_IN`: 0.5, 0.75, and 1.0. The code uses 0.75. To switch, change that one constant. The screenshots for each option are in `triplog-map-screenshots/shaded/next/options-*.png`.

Click-in zooms at 1440 by 900, with the overview at 7.44:

| City | Before | After |
| --- | --- | --- |
| Kyoto | 8.65 | 10.65 |
| Osaka | 9.95 | 10.70 |
| Tokyo | 8.74 | 9.49 |

### Why Kyoto gets more

The map area above the sheet is wide and short, about 1100 by 312 pixels. Kyoto's boundary reaches far north into the mountains, so it is about 1.7 times taller than wide. Kyoto's height limits the fit, and the city ends up small on screen. Osaka's boundary is wider than tall, so it fits closer. Kyoto's extra 1.25 levels bring it to about the same scale as Osaka.

### Where the extra zoom is centred

The extra zoom keeps the city's centre point at the spot on screen where the fit put it. The design requirement is to keep the centre from the fit. The fit's camera centre is the middle of the whole map. That point sits below the map area above the sheet. Zooming in on that point pushes everything upward. With Kyoto's 2.0 extra levels, downtown Kyoto ended up behind the title. Zooming around the city's centre point keeps downtown Kyoto in the lower half of the map area, and keeps Osaka and Tokyo near the middle. `kyoto-alt-camera-centre-anchor.png` shows the version that was not used.

## Outline of the open city

While a city is open, its black outline stays at full opacity at every zoom. That includes zooms past the click-in zoom and zooming back out with the sheet still open. The city's fill fades as before. The other cities keep the outline that fades with their shading. After you go back to the overview, the city's outline fades again. Outline widths are unchanged: 0.7 px at rest and 1.5 px on hover.

## Draggable sheet

A grip at the top of the sheet changes its height. The sheet has three stops:

- Closed.
- Default, 46% of the map.
- Expanded, up to the bottom of the title area, 150 px from the top, or 120 px on narrow screens. At 1440 by 900 this is 83% of the map.

While you drag the grip with a mouse or a finger, the sheet follows the pointer. On release, the sheet snaps to the nearest stop. Dragging well below the default height closes the sheet and returns to the overview. A short drag down snaps back to the default.

A tap on the grip toggles between default and expanded. The grip is a button named "Resize the photo panel". From the keyboard, Arrow Up expands, Arrow Down returns to the default, and Enter or Space toggles.

Opening a city always starts at the default height, and going back resets it. **All cities**, the close button, Escape, and a click on the empty map still close the sheet at any height.

The click-in camera and the title's focus point use the default sheet height, not the dragged height. Resizing the sheet does not move the map or change the title.

The attribution and the photo pin layer stay above the sheet at any height. The pin is clipped at the top of the sheet, so it never draws over the photos. The approximate-location banner is hidden while the sheet is expanded, because it would cover the sheet header. Each photo card still shows its **Approx.** tag.

Three later fixes make the grip drag work as described above:

- In narrow windows, the map attribution sits just above the grip. A drag down on the grip could turn into a drag of the attribution link, and the sheet snapped back instead of closing. Native drags are now blocked only while a grip drag is under way.
- Escape during a grip drag closed the sheet, but the drag stayed live. The release that followed snapped the closed sheet to expanded. Going back now ends any drag first.
- When a drag closed the sheet, its top edge jumped about 53 px up before the sheet slid away. A drag-close now keeps the released height until the close animation ends.

## Sheet header

The sheet header shows the English city name and the photo count, for example "Tokyo 100 photos". The Japanese name is gone from the header. The export still writes `nameJa` to `shaded.json`.

## Cities without a boundary yet

The guard from the eleven-cities work is now on this branch too. A city with no boundary in `city_boundaries.geojson` stays in the city list and can open its photo sheet, but it is not drawn, labelled, or used to fit the camera. The closer click-in, the kept outline, and the sheet drag all apply only to cities that have a boundary. Hovering also skips cities without a boundary, which the guard alone did not do.

## Resizing the window

A resize refits the click-in camera for the new window size, so every city's click-in zoom changes. The shading used to follow that zoom too, so a resize could push the shading point past the zoom you were at. The shading came back and the title changed to "Japan" with a city still open.

Now a resize only moves the shading point for cities whose shading is already gone at the current zoom. It never moves it past the zoom you are at, so the title keeps the city name. Zooming out past that point still brings the shading and "Japan" back, and the next click on a city still flies to the click-in for the new window size.

## Open question

- Pick the click-in option: 0.5, 0.75, or 1.0. The code uses 0.75 until the option is selected.
