# Fan trial: the owner's phone as the sensor

A measured test of the phone check (`/record`, `server/phone.py`) on a real table fan: does a coin taped to one
blade make the phone's 10-second check go past the fan's alarm level, and do healthy checks stay below it?
Written by `tools/fan_trial.py` from the checks the server stored. **Blank until it is run on a real fan.**

## How to run it

1. Start Dhadkan (`.\dev.ps1 serve`) and an HTTPS tunnel (`.\dev.ps1 tunnel`); open `<tunnel>/record/trial`
   on the phone.
2. Pick or add the fan. Fan on at a fixed speed, phone on the fan's base, the same spot each time.
3. 3 checks learn its normal, then 5 healthy checks.
4. Switch the fan off, tape a coin to one blade, switch it on at the same speed, 5 more checks.
5. On the laptop: `.\dev.ps1 fan-trial <trial id shown on the page>`.

## Result

| | |
|---|---|
| Trial | _not run yet_ |
| When (UTC) | _not run yet_ |
| Machine | _not run yet_ |
| Phone(s) | _not run yet_ |
| Accelerometer rate measured (Hz) | _not run yet_ |
| Normal learned from | _not run yet_ |
| **Catch rate** (coin checks flagged) | **_not run yet_** |
| **False alarms** (healthy checks flagged) | **_not run yet_** |
| Told "sounds off" (flagged twice in a row: healthy / coin) | _not run yet_ |
| Healthy scores (1.0 = alarm level) | _not run yet_ |
| Coin scores (1.0 = alarm level) | _not run yet_ |
| Notes | _not run yet_ |

## What this does and does not show

* One fan, one phone, one kind of fault, a handful of checks. It shows the phone path works end to end on a
  real machine; it is not a detection rate for factory machines.
* The score comes from the microphone. Note on the accelerometer: the phone's accelerometer reports about 60-200 Hz through the browser (rate measured per check): it only checks that the phone stayed still; the score comes from the microphone.
* A normal learned from 3 checks is a short learning period, labelled as such in the app.
* One flagged check is "not sure yet, check once more"; the owner hears "sounds off" only when the next check,
  phone lifted and put back, is flagged too. The catch rate above counts single checks.
