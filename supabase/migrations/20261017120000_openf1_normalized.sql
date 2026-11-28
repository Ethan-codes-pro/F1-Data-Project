-- One typed table per OpenF1 endpoint.
-- openf1_api_responses stays the raw cache used to skip repeat HTTP calls.
-- The notebook uses the service role key, which bypasses RLS.

CREATE TABLE IF NOT EXISTS public.openf1_meetings (
  meeting_key integer PRIMARY KEY,
  year integer,
  meeting_name text,
  meeting_official_name text,
  country_name text,
  country_code text,
  country_key integer,
  country_flag text,
  location text,
  circuit_key integer,
  circuit_short_name text,
  circuit_type text,
  circuit_image text,
  circuit_info_url text,
  date_start timestamptz,
  date_end timestamptz,
  gmt_offset text,
  is_cancelled boolean
);

CREATE INDEX IF NOT EXISTS openf1_meetings_year_idx ON public.openf1_meetings (year);

CREATE TABLE IF NOT EXISTS public.openf1_sessions (
  session_key integer PRIMARY KEY,
  meeting_key integer,
  year integer,
  session_name text,
  session_type text,
  country_name text,
  country_code text,
  country_key integer,
  location text,
  circuit_key integer,
  circuit_short_name text,
  date_start timestamptz,
  date_end timestamptz,
  gmt_offset text,
  is_cancelled boolean
);

CREATE INDEX IF NOT EXISTS openf1_sessions_meeting_idx ON public.openf1_sessions (meeting_key);
CREATE INDEX IF NOT EXISTS openf1_sessions_year_idx ON public.openf1_sessions (year);

CREATE TABLE IF NOT EXISTS public.openf1_drivers (
  session_key integer NOT NULL,
  driver_number integer NOT NULL,
  meeting_key integer,
  first_name text,
  last_name text,
  full_name text,
  name_acronym text,
  broadcast_name text,
  team_name text,
  team_colour text,
  country_code text,
  headshot_url text,
  PRIMARY KEY (session_key, driver_number)
);

CREATE INDEX IF NOT EXISTS openf1_drivers_meeting_idx ON public.openf1_drivers (meeting_key);

CREATE TABLE IF NOT EXISTS public.openf1_championship_drivers (
  session_key integer NOT NULL,
  driver_number integer NOT NULL,
  meeting_key integer,
  position_start integer,
  position_current integer,
  points_start double precision,
  points_current double precision,
  PRIMARY KEY (session_key, driver_number)
);

CREATE INDEX IF NOT EXISTS openf1_championship_drivers_meeting_idx
  ON public.openf1_championship_drivers (meeting_key);

CREATE TABLE IF NOT EXISTS public.openf1_championship_teams (
  session_key integer NOT NULL,
  team_name text NOT NULL,
  meeting_key integer,
  position_start integer,
  position_current integer,
  points_start double precision,
  points_current double precision,
  PRIMARY KEY (session_key, team_name)
);

CREATE INDEX IF NOT EXISTS openf1_championship_teams_meeting_idx
  ON public.openf1_championship_teams (meeting_key);

CREATE TABLE IF NOT EXISTS public.openf1_laps (
  session_key integer NOT NULL,
  driver_number integer NOT NULL,
  lap_number integer NOT NULL,
  meeting_key integer,
  date_start timestamptz,
  lap_duration double precision,
  duration_sector_1 double precision,
  duration_sector_2 double precision,
  duration_sector_3 double precision,
  i1_speed integer,
  i2_speed integer,
  st_speed integer,
  is_pit_out_lap boolean,
  segments_sector_1 integer[],
  segments_sector_2 integer[],
  segments_sector_3 integer[],
  PRIMARY KEY (session_key, driver_number, lap_number)
);

CREATE INDEX IF NOT EXISTS openf1_laps_meeting_idx ON public.openf1_laps (meeting_key);

CREATE TABLE IF NOT EXISTS public.openf1_stints (
  session_key integer NOT NULL,
  driver_number integer NOT NULL,
  stint_number integer NOT NULL,
  meeting_key integer,
  compound text,
  lap_start integer,
  lap_end integer,
  tyre_age_at_start integer,
  PRIMARY KEY (session_key, driver_number, stint_number)
);

CREATE INDEX IF NOT EXISTS openf1_stints_meeting_idx ON public.openf1_stints (meeting_key);

CREATE TABLE IF NOT EXISTS public.openf1_pit (
  session_key integer NOT NULL,
  driver_number integer NOT NULL,
  date timestamptz NOT NULL,
  meeting_key integer,
  lap_number integer,
  stop_duration double precision,
  lane_duration double precision,
  pit_duration double precision,
  PRIMARY KEY (session_key, driver_number, date)
);

CREATE INDEX IF NOT EXISTS openf1_pit_meeting_idx ON public.openf1_pit (meeting_key);

CREATE TABLE IF NOT EXISTS public.openf1_starting_grid (
  session_key integer NOT NULL,
  position integer NOT NULL,
  meeting_key integer,
  driver_number integer,
  lap_duration double precision,
  PRIMARY KEY (session_key, position)
);

CREATE INDEX IF NOT EXISTS openf1_starting_grid_driver_idx
  ON public.openf1_starting_grid (session_key, driver_number);

CREATE TABLE IF NOT EXISTS public.openf1_session_result (
  session_key integer NOT NULL,
  driver_number integer NOT NULL,
  meeting_key integer,
  position integer,
  duration jsonb,
  gap_to_leader jsonb,
  number_of_laps integer,
  dnf boolean,
  dns boolean,
  dsq boolean,
  PRIMARY KEY (session_key, driver_number)
);

CREATE INDEX IF NOT EXISTS openf1_session_result_meeting_idx
  ON public.openf1_session_result (meeting_key);

CREATE TABLE IF NOT EXISTS public.openf1_position (
  session_key integer NOT NULL,
  driver_number integer NOT NULL,
  date timestamptz NOT NULL,
  meeting_key integer,
  position integer,
  PRIMARY KEY (session_key, driver_number, date)
);

CREATE INDEX IF NOT EXISTS openf1_position_meeting_idx ON public.openf1_position (meeting_key);

CREATE TABLE IF NOT EXISTS public.openf1_intervals (
  session_key integer NOT NULL,
  driver_number integer NOT NULL,
  date timestamptz NOT NULL,
  meeting_key integer,
  interval text,
  gap_to_leader text,
  PRIMARY KEY (session_key, driver_number, date)
);

CREATE INDEX IF NOT EXISTS openf1_intervals_meeting_idx ON public.openf1_intervals (meeting_key);

CREATE TABLE IF NOT EXISTS public.openf1_overtakes (
  session_key integer NOT NULL,
  date timestamptz NOT NULL,
  overtaking_driver_number integer NOT NULL,
  overtaken_driver_number integer NOT NULL,
  meeting_key integer,
  position integer,
  PRIMARY KEY (session_key, date, overtaking_driver_number, overtaken_driver_number)
);

CREATE INDEX IF NOT EXISTS openf1_overtakes_meeting_idx ON public.openf1_overtakes (meeting_key);

CREATE TABLE IF NOT EXISTS public.openf1_race_control (
  session_key integer NOT NULL,
  date timestamptz NOT NULL,
  category text NOT NULL,
  message text NOT NULL,
  meeting_key integer,
  flag text,
  scope text,
  driver_number integer,
  lap_number integer,
  sector integer,
  qualifying_phase integer,
  PRIMARY KEY (session_key, date, category, message)
);

CREATE INDEX IF NOT EXISTS openf1_race_control_driver_idx
  ON public.openf1_race_control (session_key, driver_number);

CREATE TABLE IF NOT EXISTS public.openf1_weather (
  session_key integer NOT NULL,
  date timestamptz NOT NULL,
  meeting_key integer,
  air_temperature double precision,
  track_temperature double precision,
  humidity double precision,
  pressure double precision,
  rainfall integer,
  wind_direction integer,
  wind_speed double precision,
  PRIMARY KEY (session_key, date)
);

CREATE INDEX IF NOT EXISTS openf1_weather_meeting_idx ON public.openf1_weather (meeting_key);

CREATE TABLE IF NOT EXISTS public.openf1_team_radio (
  session_key integer NOT NULL,
  driver_number integer NOT NULL,
  date timestamptz NOT NULL,
  meeting_key integer,
  recording_url text,
  PRIMARY KEY (session_key, driver_number, date)
);

CREATE INDEX IF NOT EXISTS openf1_team_radio_meeting_idx ON public.openf1_team_radio (meeting_key);

CREATE TABLE IF NOT EXISTS public.openf1_car_data (
  session_key integer NOT NULL,
  driver_number integer NOT NULL,
  date timestamptz NOT NULL,
  meeting_key integer,
  speed integer,
  rpm integer,
  n_gear integer,
  throttle integer,
  brake integer,
  drs integer,
  PRIMARY KEY (session_key, driver_number, date)
);

CREATE INDEX IF NOT EXISTS openf1_car_data_meeting_idx ON public.openf1_car_data (meeting_key);

CREATE TABLE IF NOT EXISTS public.openf1_location (
  session_key integer NOT NULL,
  driver_number integer NOT NULL,
  date timestamptz NOT NULL,
  meeting_key integer,
  x integer,
  y integer,
  z integer,
  PRIMARY KEY (session_key, driver_number, date)
);

CREATE INDEX IF NOT EXISTS openf1_location_meeting_idx ON public.openf1_location (meeting_key);

DO $$
DECLARE
  typed_table text;
BEGIN
  FOREACH typed_table IN ARRAY ARRAY[
    'openf1_meetings',
    'openf1_sessions',
    'openf1_drivers',
    'openf1_championship_drivers',
    'openf1_championship_teams',
    'openf1_laps',
    'openf1_stints',
    'openf1_pit',
    'openf1_starting_grid',
    'openf1_session_result',
    'openf1_position',
    'openf1_intervals',
    'openf1_overtakes',
    'openf1_race_control',
    'openf1_weather',
    'openf1_team_radio',
    'openf1_car_data',
    'openf1_location'
  ]
  LOOP
    EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY', typed_table);
    EXECUTE format(
      'REVOKE ALL ON TABLE public.%I FROM PUBLIC, anon, authenticated',
      typed_table
    );
    EXECUTE format('GRANT ALL ON TABLE public.%I TO service_role', typed_table);
  END LOOP;
END $$;
