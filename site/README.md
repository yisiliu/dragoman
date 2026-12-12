# The demo page

Published at <https://yisiliu.github.io/dragoman/>. `index.html` is written by hand; `data.js` and `audio/` are
written by `bench/demo_site.py build` from runs of `bench/demo.py` (see `docs/DEVELOPMENT.md`).

Each recording was fed once, in real time, to the product configuration on a MacBook Pro (M3 Max).
`audio/<id>.src.m4a` is the excerpt, `audio/<id>.out.m4a` what the system spoke, placed where it
played. Nothing was cut out of an excerpt or run again to get a better take.

## Recordings and their terms

These files are not under the repository's GPL. Each excerpt, and the interpretation made from it,
is shared on the terms of its source:

| Demo | Source (Wikimedia Commons) | Speaker | Terms | Excerpt |
|---|---|---|---|---|
| `moon` | [President Kennedys Speech at Rice University.wav](https://commons.wikimedia.org/wiki/File:President_Kennedys_Speech_at_Rice_University.wav) | John F. Kennedy, recorded by NASA | Public domain | 477.0–584.8 s |
| `suegod` | [Zh-状告上帝.ogg](https://commons.wikimedia.org/wiki/File:Zh-状告上帝.ogg) | Landxia | CC BY 4.0 | 12.8–109.0 s |
| `treetops` | [Zh-树顶旅馆.ogg](https://commons.wikimedia.org/wiki/File:Zh-树顶旅馆.ogg) | Vesekskiy | CC BY-SA 4.0 | 16.2–99.5 s |
| `solar` | [En-Solar wind-article.ogg](https://commons.wikimedia.org/wiki/File:En-Solar_wind-article.ogg) | ScientistBuilder | CC BY-SA 4.0 | 17.6–117.8 s |

The spoken articles read text from Wikipedia (CC BY-SA 4.0). The interpreter's voice is a preset
voice of Qwen3-TTS, not a recording of a person.
