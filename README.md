# Sanctions screening engine on the real OFAC SDN list

A Python name screener that fuzzy-matches people and companies against the public
OFAC Specially Designated Nationals (SDN) list, measures its own accuracy on a
labelled 500-name test set, and runs alerts through a disposition workflow with
an audit log and an Excel review queue.

Portfolio project. It screens on names only and is not a compliance tool.

## Results

List data: OFAC SDN downloaded 18 December 2026. 17,710 listed individuals and
organisations, 37,728 names once aliases are included. Vessels and aircraft are
excluded by default.

Test set: 500 names, 250 real SDN names damaged in nine controlled ways and 250
clean names. Screening all 500 takes about 5 seconds on a laptop.

| Alert threshold | Precision | Recall | False-positive rate | Alert rows to review |
|---:|---:|---:|---:|---:|
| 75 | 75.7% | 99.6% | 32.0% | 1,371 |
| 80 | 87.3% | 99.2% | 14.4% | 703 |
| 82 | 95.4% | 98.8% | 4.8% | 525 |
| **85** | **99.2%** | **98.8%** | **0.8%** | **388** |
| 88 | 99.6% | 94.4% | 0.4% | 289 |
| 90 | 99.6% | 93.6% | 0.4% | 265 |
| 95 | 100.0% | 73.2% | 0.0% | 187 |
| 100 (exact) | 100.0% | 45.6% | 0.0% | 115 |

Full table: `output/metrics_by_threshold.csv`. Recall by damage type:
`output/rate_by_perturbation.csv`.

**Why 85.** Below 85 the false-positive rate climbs fast (4.8% at 82, 14.4% at
80) for almost no extra recall. Above it, recall falls: at 88 the screener
starts missing two-typo names and transliterations. In sanctions screening a
missed match costs far more than a wasted review, so the threshold sits at the
lowest score where analyst workload is still manageable. Exact matching alone
would have caught 45.6% of the true matches.

**Hold-out check.** One fix (recognising a legal-form word with a typo in it,
such as `CMOPANY`) came from reading the misses on this test set, so the table
above is slightly flattering. On a fresh 500-name set built with a different
random seed, never used for tuning, threshold 85 gives precision 96.8%, recall
95.2% and a false-positive rate of 3.2%
(`output/testset_holdout_seed7/metrics_by_threshold.csv`). Quote those numbers
when asked how it generalises.

### What it still misses at 85

- A typo inside a short legal suffix (`KOURF OWOO` for `KOURF OOO`).
- Two given names kept out of five (`SALMAN, Isa` for `SALMAN, Isa Saleh Isa Mohamed`).
- A legal word glued to another word (`airlinescompany`).

### What causes false positives at 85

- A short clean name whose words are contained in a listed name
  (`Li Hassan` scores 94 against `ALI, Hassan`).
- A clean name sharing surname and given name with a longer listed name
  (`Omar Fernandez` against `PRIETO FERNANDEZ, Omar Jose`).

## How it works

1. **Load** (`screener/load.py`). Reads `sdn.csv` and `alt.csv` into one row per
   name, so a party with five aliases is screened six times. A UN consolidated
   list loader is included (`--with-un`).
2. **Normalise** (`screener/normalize.py`). Upper-case, strip accents and
   punctuation; fold common romanisations to one spelling (Mohammed, Mohamed and
   Muhammad become one token); for companies remove legal forms (Ltd, LLC, GmbH,
   OOO, Joint Stock Company and about 60 more).
3. **Match** (`screener/match.py`). Stage 1 scores every query against every
   list name with three fast measures and keeps the best 40 candidates. Stage 2
   rescores them and takes the highest of:
   - `token_sort`: handles word order (`Vladimir Ivanov` / `IVANOV, Vladimir`)
   - `compact`: handles spacing (`AERO CARIBBEAN` / `AEROCARIBBEAN`)
   - `token_align`: handles missing words, deducting 7% per unmatched word and
     requiring at least two matched words
   The best-scoring name per listed party is kept, so one party raises one alert.
4. **Evaluate** (`screener/testset.py`, `screener/evaluate.py`). Builds the
   labelled set and sweeps thresholds 70 to 100.
5. **Disposition** (`screener/workflow.py`). Alerts live in SQLite. Each decision
   is `TRUE_MATCH`, `FALSE_POSITIVE` or `ESCALATE` with a reason code.
6. **Review queue** (`screener/export_xlsx.py`). Exports alerts to Excel with
   dropdowns, and imports analysts' decisions back through the same rules.

### Controls in the disposition workflow

- The reason code must belong to the chosen decision (12 codes, three groups).
- `TRUE_MATCH` and `ESCALATE` require a written note.
- A `TRUE_MATCH` stays `PENDING_APPROVAL` until a different person approves it.
- Every action is appended to `audit_log`. Each entry stores a SHA-256 hash of
  itself and the previous entry, so an edited or deleted entry breaks the chain.
  `audit-verify` checks it.

## Run it

```bash
pip install -r requirements.txt
python -m screener download                 # refresh OFAC (and UN) list files
python -m screener build-testset            # output/testset.csv (500 names)
python -m screener evaluate                 # metrics by threshold
python -m screener screen output/testset.csv --threshold 85
python examples/demo_dispositions.py        # a few sample decisions
python -m screener queue-export             # output/review_queue.xlsx
python -m screener import-dispositions output/review_queue.xlsx --analyst you
python -m screener audit-verify
python -m screener audit-export             # output/audit_log.csv
python -m pytest -q                         # 8 unit tests
```

Screen your own file: any CSV with a `name` column (optional `id`, `type`).

```bash
python -m screener screen my_customers.csv --threshold 85 --batch onboarding-jan
python -m screener disposition A-000012 FALSE_POSITIVE FP-GEO --analyst you
python -m screener disposition A-000031 TRUE_MATCH TM-EXACT --analyst you --note "Registration number matches"
python -m screener approve A-000031 --approver someone_else
```

## Test set design

| Type | Count | How it is made |
|---|---:|---|
| typo_1 / typo_2 | 40 / 30 | one or two random character edits |
| word_order | 30 | `LAST, First` rewritten as `First Last`; company words rotated |
| suffix_variant | 30 | legal form swapped, added or dropped (LTD / LIMITED / LLC) |
| alias_exact / alias_typo | 25 / 25 | a listed alias, as published or with one typo |
| transliteration | 35 | up to two romanisation swaps (KH/H, OU/U, OV/OFF, Y/I ...) |
| missing_middle | 20 | middle names removed |
| spacing_punct | 15 | punctuation removed, two words run together |
| clean_person / clean_company | 90 / 60 | invented names, plus 30 well-known real companies |
| same_surname_other_person | 60 | a listed surname with different given names |
| shared_word_other_company | 40 | one distinctive word from a listed company, rest different |

Any clean name identical to a listed name after normalisation is discarded
when the set is built.

## Limitations

- **The test set is synthetic damage applied to real names**, written by the same
  person as the matcher. Real customer data will have errors the generator did
  not think of. The transliteration swaps were kept wider than the normaliser's
  own rules to reduce this, but it does not remove it.
- **The clean names are invented.** A real customer base, especially one with
  many Arabic or Russian names, will produce a higher false-positive rate.
- **Names only.** Real dispositions rely on date of birth, country and
  identifiers. The reason codes assume that data exists; the screener does not
  use it.
- **Latin script only.** Cyrillic, Arabic and Chinese originals are not matched.
- **Positive test names have at least two words and eight letters.** Very short
  single-word names are harder and are not measured here.
- **Only OFAC is evaluated.** The UN loader works (1,008 parties, 3,778 names)
  but the UK list is not included.

## Layout

```
screener/     normalize, load, match, testset, evaluate, workflow, export_xlsx, CLI
tests/        unit tests
examples/     sample dispositions
data/         OFAC and UN list files as downloaded
output/       test sets, metrics, review queue, audit log, SQLite database
```
"# sanctions-screener" 
