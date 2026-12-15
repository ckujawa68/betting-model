# Hot streaks, passing and big covers vs the closing spread (2026-12-15)

Run: python experiments/hot_streaks_v1.py <repo> <dir with hoopR-nba-data and hoopR-mbb-data team box parquet>. Team box scores from sportsdataverse hoopR (public), matched to our closing spreads by date and both teams. Every feature uses only games before the one being bet.

```
matched 13,206 of 24,426 history games to box scores

===== NBA: 12,890 games with box score + closing spread, seasons 2015-16..2025-26
Cover rate by decile of the pre-game feature (each team-game; 0.500 = no effect; need 0.524 to profit at -110):
Team passing HOT (assists per basket, last 5 vs season) coldest 10%: 0.500   hottest 10%: 0.509 (n=2,318, z=+0.9; early seasons 0.500, later 0.519)
Team assists HOT (raw assists, last 5 vs season)     coldest 10%: 0.512   hottest 10%: 0.499 (n=2,318, z=-0.1; early seasons 0.499, later 0.499)
Team shooting HOT (eFG%, last 5 vs season)           coldest 10%: 0.501   hottest 10%: 0.518 (n=2,318, z=+1.7; early seasons 0.524, later 0.513)
Team 3-point shooting HOT (last 5 vs season)         coldest 10%: 0.491   hottest 10%: 0.503 (n=2,318, z=+0.2; early seasons 0.492, later 0.514)
Team covering big lately (avg cover margin, last 5)  coldest 10%: 0.519   hottest 10%: 0.507 (n=2,448, z=+0.7; early seasons 0.512, later 0.504)
OPPONENT shooting hot                                coldest 10%: 0.499   hottest 10%: 0.482 (n=2,318, z=-1.7; early seasons 0.476, later 0.487)
Covered 3 straight (3 = hottest)                     0 of 3: 0.524 (n=3,259)  1 of 3: 0.491 (n=9,795)  2 of 3: 0.501 (n=9,153)  3 of 3: 0.502 (n=2,923)

-- nba: games decided by 10+ points against the spread: 5,005 of 11,522 (43%)
Pre-game averages (what was known before tip):
                  teams that MISSED big  teams that COVERED big
ast_rate_hot                     0.0041                  0.0047
efg_hot                          0.0042                  0.0043
fg3_hot                          0.0021                  0.0024
tov_hot                         -0.4386                 -0.4218
cover_m_l5                      -0.0166                  0.0084
ats_streak                       1.4861                  1.4563
opp_ast_rate_hot                 0.0047                  0.0041
opp_efg_hot                      0.0043                  0.0042
Model trained on big covers, bet its 20% most confident on later seasons, ALL games: 0.491 cover (n=2,512; need .524 at -110)
Model trained on big covers, bet its 20% most confident on later seasons, big-margin games only: 0.496 cover (n=1,132; need .524 at -110)
(the second line is not bettable: you cannot know in advance which games will be decided by 10+)
matched 47,748 of 49,017 history games to box scores

===== CBB: 46,342 games with box score + closing spread, seasons 2015-16..2026-27
Cover rate by decile of the pre-game feature (each team-game; 0.500 = no effect; need 0.524 to profit at -110):
Team passing HOT (assists per basket, last 5 vs season) coldest 10%: 0.497   hottest 10%: 0.507 (n=6,183, z=+1.1; early seasons 0.494, later 0.518)
Team assists HOT (raw assists, last 5 vs season)     coldest 10%: 0.501   hottest 10%: 0.503 (n=6,183, z=+0.4; early seasons 0.498, later 0.507)
Team shooting HOT (eFG%, last 5 vs season)           coldest 10%: 0.493   hottest 10%: 0.508 (n=6,183, z=+1.3; early seasons 0.501, later 0.514)
Team 3-point shooting HOT (last 5 vs season)         coldest 10%: 0.508   hottest 10%: 0.508 (n=6,183, z=+1.2; early seasons 0.506, later 0.509)
Team covering big lately (avg cover margin, last 5)  coldest 10%: 0.510   hottest 10%: 0.506 (n=7,673, z=+1.1; early seasons 0.498, later 0.513)
OPPONENT shooting hot                                coldest 10%: 0.507   hottest 10%: 0.492 (n=6,183, z=-1.3; early seasons 0.499, later 0.486)
Covered 3 straight (3 = hottest)                     0 of 3: 0.508 (n=11,143)  1 of 3: 0.499 (n=32,414)  2 of 3: 0.500 (n=30,941)  3 of 3: 0.498 (n=10,067)

-- cbb: games decided by 10+ points against the spread: 10,569 of 29,337 (36%)
Pre-game averages (what was known before tip):
                  teams that MISSED big  teams that COVERED big
ast_rate_hot                    -0.0014                 -0.0002
efg_hot                          0.0029                  0.0033
fg3_hot                          0.0035                  0.0040
tov_hot                         -0.4534                 -0.4597
cover_m_l5                       0.0809                  0.0055
ats_streak                       1.4852                  1.4840
opp_ast_rate_hot                -0.0002                 -0.0014
opp_efg_hot                      0.0033                  0.0029
Model trained on big covers, bet its 20% most confident on later seasons, ALL games: 0.510 cover (n=6,351; need .524 at -110)
Model trained on big covers, bet its 20% most confident on later seasons, big-margin games only: 0.512 cover (n=2,266; need .524 at -110)
(the second line is not bettable: you cannot know in advance which games will be decided by 10+)
```
