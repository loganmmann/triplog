# Cover slides

The full-screen cover on the home page shows the photos listed in `slides.json`, in that order. To change a slide, edit the list and put the photo in `photos/`.

```json
{"photo": "deathvalley-cave.jpg", "location": "Death Valley, California", "position": "50% 40%"}
```

- `photo` (required): the file name in `photos/`.
- `location` (required): the small-caps label at the bottom left.
- `position` (optional): where the photo is anchored when the window crops it, as two percentages such as `"50% 40%"`. The default is `"50% 50%"`.

A single slide shows with no arrows or dots. `tests/test_home_cover.py` checks the file and the photos.
