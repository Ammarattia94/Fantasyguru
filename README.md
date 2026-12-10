# Fantasy Guru

A separate Instagram account for Fantasy Premier League: injuries, price changes, buy/sell calls,
captain picks, gameweek round-ups and reviews. Every number comes from the official FPL API.

## How it runs

GitHub Actions checks every few minutes whether a post is due (`config.yaml`, Cairo time), builds the
images, serves them from GitHub Pages and publishes them to Instagram. `state/posted.json` remembers
what went out. Nothing is posted until the `IG_USER_ID` and `IG_ACCESS_TOKEN` secrets are set:

```
pip install -r requirements-dev.txt
python scripts/setup_github.py
```

To preview a post without posting: Actions > Post to Instagram > Run workflow, with "Dry run" ticked.

## Post types

| File | Post | When |
|---|---|---|
| 01_price_changes | Risers and fallers this gameweek | daily, morning |
| 02_price_watch | Closest to rising / falling tonight (FPL's own transfer meter) | daily, evening |
| 03_injuries | New injury and suspension flags, most-owned first | daily, when flags change |
| 04_roundup | Returns for one kickoff slot: goals, assists, clean sheets, bonus | after each kickoff slot |
| 05_fixtures | Next gameweek fixtures with difficulty, Cairo time | before the gameweek |
| 06_buy_sell | 3 buys, 3 sells with projected points and next 4 fixtures | daily |
| 07_captain | Captain picks from FPL's expected points | deadline day |
| 08_team_of_week | FPL team of the week on a pitch | after the gameweek |
| 09_gw_review | Average and highest score, most captained, popular blanks, chips played | after the gameweek |
| 10_due_a_haul | Attackers creating more than they've scored | weekly |
| 11_suspension_watch | Players one yellow card from a ban | before the gameweek |

The design lives in `src/fantasyguru/templates/`. Three looks share the same layouts:

- **comic** (`_comic.html.j2`): newsprint, halftone dots, hard black ink. Samples in `samples_comic/`.
- **guru** (`_guru.html.j2`): anime power-up style on night indigo. Samples in `samples_guru/`.
- **clean** (`_base.html.j2`): paper and plain titles.

`theme` in `config.yaml` is one look, or a list (`[comic, guru]`) to pick one at random for each post.

```
set PYTHONPATH=src
python -m fantasyguru samples samples_comic --theme comic
python -m fantasyguru samples samples_guru --theme guru
python profile.py profile_options
```
