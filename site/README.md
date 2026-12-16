# The demo page

Published at <https://yisiliu.github.io/dragoman/>. `index.html` is written by hand; `data.js` and `audio/` are
written by `bench/demo_site.py build` from runs of `bench/demo.py` (see `docs/DEVELOPMENT.md`).

Each recording was fed once, in real time, to the product configuration on a MacBook Pro (M3 Max).
`audio/<id>.src.m4a` is the excerpt, `audio/<id>.out.m4a` what the system spoke, placed where it
played. Nothing was cut out of an excerpt or run again to get a better take.

## Recordings and their terms

These files are not under the repository's GPL. Each excerpt, and the interpretation made from it,
is shared on the terms of its source:

| Demo | Source | Speaker | Terms | Excerpt |
|---|---|---|---|---|
| `moon` | [President Kennedys Speech at Rice University.wav](https://commons.wikimedia.org/wiki/File:President_Kennedys_Speech_at_Rice_University.wav) (Wikimedia Commons) | John F. Kennedy, recorded by NASA | Public domain | 477.0–584.8 s |
| `clouds` | [Opening address, 10th Annual Conference of Network Society](https://www.youtube.com/watch?v=693TaSItizk) | Huang Sunquan | Recording by the Institute of Network Society, China Academy of Art; all rights reserved | 872.8–975.9 s |
| `lowlife` | [Talk on Chinese cyberpunk](https://www.youtube.com/watch?v=5xhONUQnlfE) | Chen Qiufan | as above | 1289.3–1423.0 s |
| `phones` | [8th Annual Conference of Network Society](https://www.youtube.com/watch?v=TT66E1IhTZY) | Lee Felsenstein | as above | 86.9–206.9 s |
| `scanner` | [7th Annual Conference of Network Society, San Francisco forum](https://www.youtube.com/watch?v=pBEdfF8YAvk) | Brewster Kahle | as above | 563.2–642.6 s |

The four conference recordings are the institute's ([caa-ins.org](https://caa-ins.org)) and are
used here with its agreement. They are not openly licensed: ask the institute before reusing them.

## Voices

In every demo the interpreter speaks with a synthetic copy of the speaker's own voice, made by the
same model from a few seconds of the same recording (`demo.py --clone-audio`: 14 seconds for `moon`,
12 for the others). None of the speakers said these words in the other language; the page says
next to each recording that the voice is a clone.
