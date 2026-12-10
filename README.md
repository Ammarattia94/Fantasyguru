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

More post types (`src/fantasyguru/more.py`) share three designs: a ranked list with one big-photo slide per player, a two-player duel and the pitch XI. Buy/sell, captain and due-a-haul are carousels in the same way.

| Post | What | When (`schedule` in `config.yaml`) |
|---|---|---|
| stat_of_day | One league-leading number, one player | daily |
| player_of_day | A player in form, big photo | daily |
| press | Official team news, club by club | daily, when there is fresh news |
| versus | Two similar players side by side | daily |
| quiz | **Reel**: a quiz question about an old FPL season, three options, a countdown, then the answer | daily |
| hot, budget, differential, set_pieces, template_xi, bonus_magnets, fixture_runs | Form, £5.5m or less, under 5% owned, penalty takers, most-owned XI, bonus points, next five matches | one each day of the week |
| dgw_alert | Double and blank gameweeks | before the deadline, only when one is coming |
| history | "Old enemies": goals and assists in the last meetings with this week's opponent (match data: ESPN) | before the deadline |
| gk_picks, def_picks, mid_picks, fwd_picks, scout_xi | Best players per position and the best XI, by FPL's expected points | before the deadline |
| clean_sheets, price_week, deadline | Defences to back, price moves this gameweek, final reminder | before the deadline |
| flops, club_points | Popular players who blanked, FPL points by club | after the gameweek |

`min_gap_minutes` and `quiet_hours` space the posts out; match round-ups, the captain post and the deadline reminder ignore both.

The design lives in `src/fantasyguru/templates/`. Every look shares the same layouts, so a post type is designed once:

- **comic** (`_comic.html.j2`): cream newsprint, halftone dots, hard black ink.
- **popart** (`_comic_pop.html.j2`): the comic on sky blue with pink and purple.
- **manga** (`_comic_manga.html.j2`): the comic in black and white with red.
- **guru** (`_guru.html.j2`): anime power-up style, purple and gold.
- **fireball** (`_guru_fireball.html.j2`): black and red, a football on fire.
- **stadium** (`_guru_stadium.html.j2`): a green night match under floodlights.
- **tactics** (`_guru_tactics.html.j2`): ice blue with a chalked tactics board.
- **clean** (`_base.html.j2`): paper and plain titles.

`theme` in `config.yaml` is one look, or a list to pick one at random for each post. Samples of each look are in `samples_<look>/`.

```
set PYTHONPATH=src
python -m fantasyguru samples samples_comic --theme comic
python -m fantasyguru samples samples_guru --theme guru
python profile.py profile_options
```
