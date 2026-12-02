# Prism backlog

Issues noticed while using Prism, oldest first. They are logged from the
Assistant panel and worked through from the top: the first `open` one is
the next one up. Fixed entries stay, with the commit that closed them, so
the record of what was wrong does not vanish with the fix.

Each entry is a heading, a few fields, and prose. Nothing here is generated
— edit it by hand whenever that is easier. To close one, set its status to
`fixed` and add a `- **Fixed**:` line naming the commit; leave the entry
itself where it is.

Two reports of one fault are **folded into the older entry**: the newer one
keeps its id and its own words, takes the status `duplicate`, and gains a
`- **Duplicate of**:` line. Only `open` entries are in the queue, so a
folded report leaves it without being deleted — an id that has been written
in a commit message must never come back meaning something else.

## PB-1 · The Book panel loses its place when the panel is resized

- **Status**: fixed
- **Fixed**: e0d9908
- **Logged**: 2026-11-24, from Claude Code, at Daniel's report
- **Seen on**: 48330d0
- **Also reported as**: PB-2, the reading position not surviving a restart —
  the same fault, folded in here

Resizing the Book dock moves the reader off the page being read. The page it
lands on is then written down as the place to come back to, so the reading
position is lost across a restart as well.

Expected: the page stays where it was and only the rendering changes size,
and the page that comes back next session is the page that was being read.

Measured on 16bb87b, headless, fit-to-width on, Coxeter open at page 60:
narrowing the panel from 560px to 336px put the reader on page 106, and
widening it to 760px put it on page 43. Neither resize brought page 60 back.

Root cause: fit-to-width rescales the page on every resize, so the
continuous layout's total height changes while the scrollbar keeps its
*pixel* value — the same offset is then a different page.
`QPdfPageNavigator` reports the move as an ordinary page change and
`BookPanel._on_page_changed` writes it to settings, which is what carries
the symptom past the end of the session.

Reported in conversation rather than through the panel: the backlog was
built in answer to it, so it is the first thing in it.

Fixed by taking the reader's place in an event filter on the view and
putting it back once the new layout exists. The capture has to be in the
filter rather than the dock's `resizeEvent`: the reflow runs *inside*
`QWidget::resize`, so a hold taken from `resizeEvent` saves the place the
reflow has already moved to — it runs without error and fixes nothing. A
zoom step turned out to move the page the same way (60 to 32) and is held
too; scrolling is not, since that is the reader moving.

## PB-2 · The Book panel's page is lost on resize or restart

- **Status**: duplicate
- **Logged**: 2026-11-25, from the Assistant panel, drafted by Ollama · llama3.2:latest
- **Seen on**: 16bb87b
- **Duplicate of**: PB-1, fixed in e0d9908

The page the Book panel is on is not kept across a window resize or an app
restart. Expected: it keeps the page and the layout.

> Reported as: Can you log this issue?

Kept rather than removed. The second report is what established that the
fault is seen across restarts too, and the words above are the ones that
were actually said about it.

## PB-3 · Creating a point or line with the canvas tools logs no command

- **Status**: open
- **Logged**: 2026-11-28, from the Assistant panel, drafted by Ollama · llama3.2:latest
- **Seen on**: a4421f7

Clicking the canvas with the point or line tool makes the element but writes
nothing to the console, so the construction is missing from the session's
script.

Expected: the same as every other canvas action — it runs as a console
command and is recorded, so a figure built by clicking replays as one built
by typing.

> Reported as: Lets log an issue: when I use the buttons to create a point or line with the mouse in the canvas, the command is not logged in the console. It should be.

## PB-4 · Nesting a form that creates something leaves a stray duplicate

- **Status**: open
- **Logged**: 2026-11-29, from Claude Code
- **Seen on**: b7b9387

Several forms read the same argument twice — once to see what sort of thing it
is, once to coerce it — and an argument that is itself a *creating* form runs
both times. The second element is the one used; the first is left on the canvas,
unlabelled and stacked exactly underneath, where nothing points at it.

Measured on b7b9387, headless, one horizon line on the canvas:

| command | elements after | should be |
| --- | --- | --- |
| `(label (point L1 1/3) Q)` | 2 points | 1 |
| `(hide (point L1 1/3))` | 2 points | 1 |
| `(rm (point L1 1/3))` | 1 point | 0 |
| `(point L1 (add-line 70 (list P1)))` | 3 lines | 1 |

`(format (point L1 1/3) 2)` is clean, so it is not every form.

Expected: a nested form runs **once**, however the form around it reads its
argument. Nesting is the language's premise — "Commands are S-expressions, so
they compose" is the first line of `prism/commands.py` — so a form that runs its
argument twice quietly contradicts it.

Root cause: the pattern at `prism/commands.py:1917`, and the same shape at
`:1867` and `:1054`:

```python
value = self._value(args[0])         # the nested form runs, and creates
...
element = self._as_element(args[0])  # it runs again, and creates again
```

`_as_element`, `_as_line` and friends take the *raw* argument and call `_value`
on it themselves, so passing them `args[n]` a second time re-evaluates it. The
fix is to coerce the value already in hand rather than the expression, which
wants a value-taking counterpart to each `_as_*` helper. `(hide …)` reaches it
by another path (`_each`), so the audit should be of every form, not only the
three found by grepping for this shape.

Found while answering a question about how to put a point on a line, not from
the panel: the stray points showed up in a `(points-on …)` list that had two
points stacked at the same place.

## PB-5 · `(book …)` opens the other book where you left it, not where you asked

- **Status**: open
- **Logged**: 2026-11-29, from Claude Code
- **Seen on**: 010c9a8

`(book coxeter 34)` turns to Coxeter, but lands on the page Coxeter was last
read at rather than on page 34. Only when the reader is **already** on the
book named does the page take effect — which is why it has gone unnoticed:
the command is usually given for the book already open.

Measured headless on 010c9a8, the shelf's two books, the reader on Whicher
(PDF page 107), Coxeter remembered at PDF page 45:

| state | `(book coxeter 34)` reports | reader ends on |
| --- | --- | --- |
| Coxeter remembered at 45 | printed 34 (PDF 45) | PDF 107 |
| Coxeter remembered at 107 | printed 96 (PDF 107) | PDF 107 |

The second row is the telling one: the *message* followed the remembered page
too, so the reported destination is read back after the jump rather than being
the page asked for. The reader does not drift there late — it is still on the
wrong page six seconds later.

Suspected cause, not yet confirmed: `BookPanel.go_to_page`
(`prism/book_panel.py:334`) returns silently unless the document is
`Status.Ready`, and switching books reloads it; the reload's own restore of the
remembered page (`_release_page`, on a 0ms timer, `prism/book_panel.py:437`)
then runs **after** the jump and puts the reader back. That is the same
machinery PB-1 added, so the fix wants to keep PB-1 fixed: a jump asked for
during a load should be remembered and applied instead of the stored page,
rather than racing it.

Found while re-running the book harness after an unrelated change, with the
reader left on Whicher; the same harness passed earlier in the week with the
reader on Coxeter.

## PB-6 · A script's commands were cut at the ends of lines

- **Status**: fixed
- **Fixed**: 403acda
- **Logged**: 2026-11-30, from Claude Code, at Daniel's report
- **Seen on**: 55d2686

A form written across two lines did not run. The Scripts panel's **Run** read
the script with `splitlines()` and gave each line to the console as a command,
so

```
(define phi (projectivity (perspectivity C L1 L3)
                          (perspectivity A L3 L2)))
```

reported `Syntax error: missing ')'` on the first line, `Syntax error:
unexpected ')'` on the second, and then `Unknown command: 'phi'` at the first
use — the symptom reported, a `(define …)` that would not take.

The same form on one line always worked, and the console's own input is one
line, so only scripts were affected. The guide prints the two-line form, which
is where the report came from.

Fixed by cutting the script into forms rather than lines
(`prism/sexpr.py`'s `split_commands`): a line is still a command, and one left
open at the end of a line takes in the lines that finish it.

## PB-7 · A pair is not opened into its elements by five forms

- **Status**: open
- **Logged**: 2026-12-01, from Claude Code
- **Seen on**: 3573a09

A pair opens into its two elements wherever elements are wanted — that is what
makes `(map join (pairs phi r))` draw a line per pair, and it is why a pair is
a value rather than a list of two. Five forms do not honour it, in two
families.

Measured on 3573a09, headless, building the conic from
`pappus-conic-construction`: `phi` a projectivity, `r` a four-point range, and
`pr` = `(pairs phi r)`, so `pr` holds eight points in four pairs.

**Three raise a Python error at the user:**

| command | gives |
| --- | --- |
| `(show pr)` | `Error: 'Pair' object has no attribute 'set_shown'` |
| `(hide pr)` | `Error: 'Pair' object has no attribute 'set_shown'` |
| `(label pr Z)` | `Error: 'Pair' object has no attribute 'set_label'` |

**Two answer, wrongly and quietly:**

| command | gives | should give |
| --- | --- | --- |
| `(diff (points) pr)` | every point | every point except those eight |
| `(intersect (points) pr)` | `()` | exactly those eight |

The second family is the worse one. `(diff …)` and `(intersect …)` are
documented as exact counterparts that divide a list in two; given a pair they
behave as though the second list were empty, so one returns everything and the
other nothing, with no refusal to notice. It cost a figure: hiding the
scaffolding of a conic with `(hide (diff (points) pr))` hid the construction's
own corresponding points along with it, and nothing said so.

Not every form is affected, so this is not the general case of PB-4's
double-evaluation. These are clean: `(join pr)`, `(map join pr)`,
`(format pr 3)`, `(take 1 pr)`, `(last 1 pr)` and `(lines-through pr)` all open
the pair, and `(meets pr)` refuses properly with *Expected a line, got P7*.

The two families suggest two causes rather than one. The three that raise each
call a setter on every element in turn and meet a `Pair` where an item was
expected, so they want the same flattening the working forms use. The two that
lie compare by membership, so a `Pair` simply matches nothing — the flattening
has to happen before the comparison, not inside it.

Expected: a pair opens into its two elements in all of them, as the guide says
it does; and failing that, a written refusal rather than an `AttributeError`.
