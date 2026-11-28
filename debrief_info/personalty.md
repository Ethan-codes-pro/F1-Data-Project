# Race debrief data by personality

## Journalist

Story of the weekend for a general reader.

- `openf1_meetings`, `openf1_sessions` — which race, circuit, and session
- `openf1_drivers` — names and teams
- `openf1_starting_grid`, `openf1_session_result` — start versus finish, gaps, DNF / DNS / DSQ
- `openf1_championship_drivers`, `openf1_championship_teams` — title and constructor implications
- `openf1_overtakes`, `openf1_race_control`, `openf1_team_radio` — passes, flags, penalties, radio
- `openf1_weather`, `openf1_pit` — conditions and when cars stopped, at story level

## Race engineer

One car’s execution: pace, tyres, stops, and traffic.

- `openf1_drivers` — the driver and teammate
- `openf1_laps` — lap time, sectors, speed traps
- `openf1_stints`, `openf1_pit` — compound, tyre age, stint length, stop time and lap
- `openf1_intervals`, `openf1_position` — gap to the car ahead and the leader, position through the race
- `openf1_starting_grid`, `openf1_session_result` — launch and the result
- `openf1_race_control`, `openf1_weather`, `openf1_team_radio` — safety car, flags, track state, calls from the pit wall
- `openf1_car_data` — wanted (speed, throttle, brake, DRS, gear); table is empty

## Technical analyst

Where time was gained or lost, and how the car behaved.

- `openf1_laps`, `openf1_stints` — sector pace and degradation by compound and tyre age
- `openf1_sessions`, `openf1_starting_grid` — practice, qualifying, and race pace in the same weekend
- `openf1_weather` — air and track temperature, rain, wind against the lap times
- `openf1_intervals`, `openf1_pit` — deltas to other cars and pit-stop loss
- `openf1_car_data`, `openf1_location` — wanted (throttle, brake, DRS, gear, rpm, and track position); both tables are empty

## Fan

What happened to the drivers they follow.

- `openf1_drivers` — name, number, team colour, headshot
- `openf1_meetings`, `openf1_sessions` — which race they are watching
- `openf1_session_result`, `openf1_starting_grid` — finish, podium, and places gained
- `openf1_overtakes`, `openf1_team_radio`, `openf1_race_control` — passes, radio, and incidents
- `openf1_championship_drivers`, `openf1_championship_teams` — points and standings after the race
