# Shuffled-prerequisites test dataset

A copy of the UIUC dataset where the prerequisites of **306 of the 489 CS / MATH / STAT / ECE
courses** were changed on purpose. The originals in `data/raw/` are untouched.

| File | What it is |
|---|---|
| `uiuc-catalog-2019-fa-shuffled.csv` | Full catalog (titles, descriptions, credits). The "Prerequisite: …" sentence in each description is rewritten. **Upload this one.** |
| `uiuc-prerequisites-shuffled.csv` | The one-code-per-column prerequisite file, with the same changes |
| `CHANGES.csv` | Every changed course: original prerequisites and new ones (opens in Excel) |

Of the 306 changes, 233 replace the prerequisites, 48 remove them all, and 25 add some where there were none.
Nothing creates a loop (A needs B and B needs A).

**Why this is a good test:** the real UIUC prerequisites are on the internet, so the model may
"remember" them, and the LoRA adapter was trained on the original data. If the advisor
answers with the **new** prerequisites, it is reading your uploaded dataset. If it gives the
**old** ones, it is answering from memory.

## Load it (as a separate test college, so the demo college stays as it is)

Run from the project folder:

```powershell
python scripts/manage.py seed-college --name "Shuffle Test University" --domain shuffle-test.edu --admin-email admin@shuffle-test.edu --admin-password "Shuffle#Test26" --files data/raw/test-shuffled/uiuc-catalog-2019-fa-shuffled.csv
```

Then:
- **College admin login:** `admin@shuffle-test.edu` / `Shuffle#Test26`
- **Student:** sign up at `/signup/student`, pick "Shuffle Test University", and use any `…@shuffle-test.edu` email.
  The code is in `data/outbox/`.

You can also sign in as an existing college admin, open **Datasets**, upload
`uiuc-catalog-2019-fa-shuffled.csv` and publish it.

## Questions to ask (new answer vs. what the real catalog says)

| Ask the advisor | Correct (shuffled) answer | Old / real answer |
|---|---|---|
| What are the prerequisites for CS 225? | MATH 241 and STAT 200 | CS 125 or ECE 220; CS 173 or MATH 213 |
| Does CS 374 have any prerequisites? | None | CS 225 |
| What do I need before CS 241? | CS 374 | CS 225, CS 233 |
| What is required for CS 173? | MATH 231 | CS 125 or ECE 220; MATH 220 or MATH 221 |
| Prerequisites for CS 233? | ECE 110 | CS 125, CS 173, CS 225 |
| What do I need for CS 411? | STAT 400 | CS 225 |
| What do I need for CS 440? | MATH 415 | CS 225, ECE 391 |
| Prerequisites for STAT 400? | CS 225 | MATH 241 |
| Prerequisites for MATH 241? | MATH 220 | MATH 231 |
| Does MATH 415 have prerequisites? | None | MATH 241 |
| What do I need for ECE 220? | MATH 241 | ECE 120 |
| Prerequisites for CS 125? | MATH 221 | MATH 112 |
| Which courses need STAT 400? (reverse question) | CS 411, plus any others in `CHANGES.csv` | — |

The other ~290 changes are random. Look up any course in `CHANGES.csv`.
The **Prerequisites** page in the app shows the parsed data directly (no AI involved), so
check there first if an answer looks wrong.

## Make a different mix

```powershell
python scripts/shuffle_prerequisites.py --seed 7
```

The same seed always gives the same result (default 2026). The 12 courses in the table above
are always the same, whatever the seed. To change them, edit `FIXED` in `scripts/shuffle_prerequisites.py`.
If you upload a new mix to the same college, rename the file first, because the loader skips a filename it has already loaded.
