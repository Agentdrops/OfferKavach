# Backtest: does public news warn early enough?

The product's biggest unknown is whether public news gives a placement office enough notice
before a recruiter delays or cancels campus offers. The backtest answers that with past cases.

For each case it walks forward from the day offers were made, one step at a time (weekly by
default). At each step it searches for news, keeps only articles published on or before that
step's date, classifies them, and applies the product's own fixed rules
(`offerkavach/services/rules.py`, unchanged) to get the status the officer would have seen that day.

It then reports, for companies that delayed or cancelled:

- the first date the status turned amber (`ask_hr`) and red (`prepare_backup`);
- how many days that was before students were told;
- whether it was before the college's hiring season closed. This matters most: after that date
  students have few backup options.

And for companies that honoured their offers: how often they would have been flagged anyway.

## Running it

From `backend/`:

```
# check the case list
uv run python -m offerkavach.backtest validate --cases /path/to/cases.csv

# see how many searches a run needs, spend nothing
uv run python -m offerkavach.backtest run --cases /path/to/cases.csv --out /path/to/report \
    --provider contextdev --dry-run

# real run (needs CONTEXTDEV_API_KEY; costs money, hence --yes)
uv run python -m offerkavach.backtest run --cases /path/to/cases.csv --out /path/to/report \
    --provider contextdev --yes
```

The default `--provider fake` uses the built-in fake provider. It knows only a few invented
companies and dates their news relative to today, so it is a smoke test of the plumbing, not a
measurement.

| Option | Default | Meaning |
| --- | --- | --- |
| `--step-days` | 7 | Days between steps. Larger means fewer searches and coarser warning dates |
| `--honoured-grace-days` | 60 | Honoured cases are replayed this long past `hiring_close_date` |
| `--window-days`, `--min-coverage` | 90, 3 | The rules settings (`RULES_WINDOW_DAYS`, `RULES_MIN_COVERAGE`) |
| `--limit` | 10 | Results asked for per search |
| `--min-warned-share` | 0.60 | Go needs at least this share of bad cases warned in time |
| `--warning-weeks` | 8 | "In time" means this many weeks before students were told |
| `--max-red-false-alarm-rate` | 0.333 | Go needs the share of honoured cases flagged red below this |
| `--warning-level` | amber | Whether amber-or-red, or red only, counts as the warning in the go line |
| `--cache-dir` | `.data/backtest-cache` | Where search results are stored |
| `--no-cache` | off | Neither read nor write the cache |
| `--skip-invalid` | off | Run the valid rows even when other rows fail validation |
| `--dry-run` | off | Print the search estimate and stop |
| `--yes` | off | Required for any provider other than `fake` |

### Cost

Searches = steps x names x 5 topics, per case. A case that runs 30 weeks with one alias is
30 x 2 x 5 = 300 searches. The tool prints the total, and how much of it is already cached,
before it does anything. A provider may make more than one billable request per search when it
pages through results. To spend less: raise `--step-days` (14 halves the cost), and list only
aliases the press really uses.

Results are cached on disk by provider, query, date range and limit, so a rerun with the same
case list and step size makes no calls. Changing `--step-days` changes the date ranges, so it
needs new searches. The fake provider is never cached.

## Assembling the case list

Columns (see `backend/offerkavach/backtest/cases.example.csv`; its rows are invented, replace them):

| Column | Meaning |
| --- | --- |
| `company` | Name as the press writes it. A legal suffix such as "Pvt Ltd" is dropped when searching |
| `outcome` | `honoured`, `delayed` or `cancelled` |
| `offer_date` | When campus offers were made at the college |
| `told_date` | When students were told of the delay or cancellation. Empty for `honoured` |
| `hiring_close_date` | When that college's campus hiring ended for the season |
| `aliases` | Other names, separated by semicolons |
| `notes` | Free text, ignored by the tool |

Dates are `YYYY-MM-DD` or `DD/MM/YYYY`. Lines starting with `#` are ignored.

Keep the real file outside the repository: it names companies next to outcomes.

What makes a list worth trusting:

- **Equal numbers of bad and honoured cases.** The go line needs both, and a list of only
  cancellations can only ever make the product look good.
- **Honoured companies that had bad news.** Include companies that announced layoffs or a
  hiring freeze in the same season and still onboarded everyone. These are the cases that
  produce false alarms; leaving them out hides the product's main weakness. Also include some
  honoured companies with a quiet season.
- **Match them.** For each bad case, pick an honoured company of similar size and sector that
  recruited in the same season, ideally at the same college.
- **One row per company per season.** A company can appear again for another year.
- **Choose cases before looking at the news.** Do not drop a case because the result is
  awkward.
- **Aim for 20 or more of each kind.** With fewer, the rates barely constrain anything (see
  the 95% ranges in the report).

Finding each date:

- `offer_date`: the placement office's own records, or the date of the campus drive. If offers
  went out over several weeks, use the first.
- `told_date`: the date on the email or letter to students, or the earliest news report that
  quotes it. Use the day students learned, not the day the press caught up. For a delay
  followed by a cancellation, use the date of the first delay notice and set `outcome` to what
  finally happened.
- `hiring_close_date`: the last campus drive of that placement season at that college, from
  the placement calendar. If unknown, use the end of the season at comparable colleges and say
  so in `notes`.
- Write the source of each date in `notes`. A date that is a guess moves the lead time by as
  much as the guess is wrong.

## Reading the report

`report.md` opens with the verdict line, then:

- **Bad cases: was there a warning in time?** Shares for amber-or-red and for red only: warned
  8+ weeks ahead, 4+ weeks ahead, before hiring closed, at all; and the median lead time among
  cases that were warned. Each share is shown as "3 of 5 (60%; 95% range 23% to 88%)". The
  range is what the sample can support. With five cases it is very wide, and that is the point.
- **Honoured cases: false alarms.** The share that showed amber at some point, red at some
  point, and either.
- **Data checks.** How many results were refused for being dated after the step or undated, and
  which cases found no news at all. A case with no results at all usually means the search did
  not reach that far back, not that nothing was written.
- **Cases.** For each, the first amber and first red dates, the lead time, whether it was
  before hiring closed, and the articles behind each with links. Read these. Ten minutes with
  the evidence tells you more than the percentages: check that each article is about the right
  company and says what the classifier thought it said.

`cases.csv` has one row per case with the same numbers. `evidence.csv` has every article used,
with its URL, publish date, the step at which it was first seen, its signal type, and the
classifier's reason.

Things to know when reading the numbers:

- A warning date is a step date: the day the officer would have seen the status. With weekly
  steps it can be up to six days after the article. Lead times are therefore slightly
  conservative.
- On offer day the replay already includes news from the previous 90 days, as the product
  would. A company with layoff news before the campus drive has a warning from day one, and
  its lead time is the whole period. One article makes the status amber; red needs at least
  two independent sources, at least one of them a strong signal. Two sources with no strong
  signal stay amber.
- Bad cases are replayed up to the day before `told_date`. News from the day itself is usually
  the cancellation being reported and is not a warning.
- Evidence ages out after the rules window (90 days), so a status can fall back. The report
  uses the first time each status appeared.
- The default go line counts amber or red as a warning but only red as a false alarm. That is
  lenient. Compare the "amber or red" column with the "amber or red" false-alarm row, and the
  "red only" column with the red row, or rerun with `--warning-level red`.

The go / no-go line is a prompt for a decision, not the decision. Small samples make every rate
here rough.

## How later news is kept out

- Each search is sent with `until` set to the step date.
- Whatever the provider returns, the tool itself drops any result whose publish date (India
  time) is after the step date, and any result with no publish date. A count of both is in the
  report. A non-zero "published after the step date" count means the provider is not honouring
  `until`.
- Only the title and snippet from the search result are read. Pages are not fetched, because a
  page can be edited after it was first published.
- A test (`test_later_news_cannot_leak_in_even_when_the_provider_ignores_until`) runs a
  provider that returns everything on every call and checks the outcome is identical to an
  honest one.

What this cannot catch: a wrong publish date from the provider, or an old article whose title
or snippet the publisher rewrote later. Spot-check dates in `evidence.csv` against the pages.

## Limits

- **Search recall for old dates.** News search indexes thin out going back in time; articles
  are deleted, paywalled or never indexed. Missing articles make the product look worse than it
  would have been (less warning) and also hide false alarms. Treat results for cases older than
  a few years with suspicion, and look at the "found no news at all" list.
- **Ten results per search.** A large company has far more news than the limit. What the
  provider ranks first decides what is seen. Raise `--limit` to check how much the answer moves.
- **Survivorship in which cases get remembered.** Cancellations that made the news are the
  ones people recall, and they are by definition the ones with coverage. A small company that
  quietly withdrew offers leaves no trace and will not be on the list, so the measured warning
  rate is an upper bound for the cases a college actually meets. Honoured cases are
  under-remembered in the opposite way, which is why they must be added on purpose.
- **Hindsight in the case list.** Whoever picks the cases knows how they ended. Pick honoured
  matches by rule (same season, sector and size), not by memory.
- **The keyword classifier's blind spots.** It reads only title and snippet and matches phrases
  from `backend/offerkavach/backtest/keywords.py`. It will:
  - miss wording that is not on the lists, euphemisms ("realigning talent"), and anything not
    in English;
  - miss risk stated only in the article body;
  - mistake a different company with the same or a longer name (a short or common company name
    makes this worse), a subsidiary, or another country's unit for the case company;
  - count layoffs in an unrelated unit, old news re-reported, and opinion pieces as signals;
  - misread some negations ("unlikely to avoid layoffs") and sarcasm;
  - not weigh the source: a forum thread counts like a national paper.

  The rules then treat any two sites as independent, even when one copied the other.
- **Not the product's agent.** The live product uses an agent with a sceptic step that can
  discard false alarms and read full pages. The backtest uses the keyword classifier instead,
  so it measures "is the signal in the news at all", not the product's final accuracy. The
  false-alarm rate here is probably higher than the product's; the warning rate may be higher
  or lower.
- **Only the news channel.** Careers-page changes, which the product also watches, cannot be
  replayed and are not counted.
- **Step size.** Weekly steps blur lead times by up to a week.

## Changing the classifier

Word lists are in `backend/offerkavach/backtest/keywords.py` and nowhere else. After changing them,
rerun: searches come from the cache, so it costs nothing. Do not tune the lists on the same
cases you report on; hold some cases back.

A model-based classifier can be added by implementing `EvidenceClassifier` and registering it
in `CLASSIFIERS` (`backend/offerkavach/backtest/classifier.py`, which lists the rules it must follow:
title and snippet only, no page fetches, no case outcome in the prompt). None ships. Note that
a model may already know how a real case ended, which a keyword list cannot.
