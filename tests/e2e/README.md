## E2E suite notes

The tests in this directory run against a real Garmin Connect session when `pytest --e2e` is enabled. Tests that write to the account (`test_calendar_probe_e2e.py`, `test_workout_crud_e2e.py`, `test_mcp_workout_writes_e2e.py`) also need `--e2e-writes`.

Some live checks are intentionally strict:

- `health hrv`
- `performance vo2max`
- `performance thresholds`

Those tests are default-enabled within the E2E suite and assume the Garmin account used for `--e2e` exposes those metrics. A `NOT_FOUND` response for those commands may indicate either missing account/device support or an endpoint regression, so the tests keep asserting success instead of treating `NOT_FOUND` as acceptable.

`activity weather` remains a best-effort live check against a recent activity and is left unchanged.

`test_personal_api_e2e.py` runs only when `GARMIN_API_KEY` is exported as well as a saved session existing. It reads each path the Personal API key serves once through each transport and requires the serialized rows to match (activity rows may lack `workout_id` through the key), and checks that the key accepts the 91-date ranges `coach snapshot` asks for.
