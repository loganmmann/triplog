# Trips

The **My Trips** cards on the home page come from `trips.json` in this folder. The photos are in `photos/`. The nine trips here are placeholders that use Unsplash photos from the design mockup.

## How to add a trip

1. Copy the photo into `photos/`. A JPG about 1080 pixels wide and under 400 KB loads well.
2. Open `trips.json` and add an entry for the trip. Put a comma between entries.
3. Pick a shape for the photo frame, or leave `shape` out to use `3/2`.
4. Reload the home page.

Here is a sample entry:

```json
{
  "photo": "iceland.jpg",
  "title": "Iceland",
  "tagline": "Black sand and glaciers",
  "description": "Black sand beaches, glacier lagoons and long summer light.",
  "shape": "4/3"
}
```

## The fields

- `photo` is the file name of the photo in `photos/`.
- `title` is the place or trip name, shown in bold under the photo.
- `tagline` is the short line under the title.
- `description` is the longer line that shows when you point at the card or move to it with the Tab key. On a touch screen it always shows.
- `shape` is optional. It is the width and height of the photo frame, such as `4/3`, `3/2`, `1/1`, or `4/5`. The photo is cropped to fill the frame.

Every field except `shape` must have text. Do not add dates.

## Where a trip shows up

On wide windows (1180 px and wider) the cards fill three columns in file order. The first trip goes in the left column, the second in the middle column, and the third in the right column. The fourth trip starts the next row in the left column, and so on. A trip added at the end of the nine placeholders lands in the left column.

On narrower windows the cards use two columns, and below 600 px one column, in the same file order. With two columns, the first trip goes in the left column, the second in the right, and the third starts again on the left.

The trip count above the cards comes from the number of entries in the file.

If `trips.json` has a mistake, the page shows "The trips could not be loaded." in place of the cards. The browser console names the problem.
